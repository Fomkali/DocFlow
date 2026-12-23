import base64
import io
import json
import logging
import os
import subprocess
import warnings
from pathlib import Path

import fitz
from PIL import Image, ImageOps

from .office import TEXT_TYPES, text_preview
from .pages import straighten, pdf_words
from .paddle_ocr_worker import DETECTOR, RECOGNIZER, MODELS, MODEL_FILES

MAX_BYTES = 50 * 1024 * 1024
MAX_PAGES = 50
FILE_TYPES = {
    **TEXT_TYPES,
    '.pdf': 'application/pdf',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.webp': 'image/webp',
}
SUPPORTED_FORMATS = 'Поддерживаются PDF, DOCX, ODT, XLSX, CSV, TXT, JPG, JPEG, PNG и WEBP.'
Image.MAX_IMAGE_PIXELS = 24_000_000
TOOLS = Path(__file__).resolve().parents[1] / 'tools'
PADDLE_ENV = TOOLS / 'paddleocr-env'
PADDLE_PYTHON = PADDLE_ENV / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
PADDLE_LABEL = f'PaddleOCR · {DETECTOR} + {RECOGNIZER} · CPU'
log = logging.getLogger(__name__)


def prepare_image(image):
    image = ImageOps.exif_transpose(image).convert('RGB')
    image.thumbnail((1600, 1600))
    return image


def image_url(image):
    buf = io.BytesIO()
    image.save(buf, format='JPEG', quality=90)
    return 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode()


def ocr_status():
    return {'engine': 'PaddleOCR', 'pack': RECOGNIZER, 'detector': DETECTOR, 'device': 'CPU',
            'languages': ['rus', 'eng'], 'configured': paddle_ocr_configured()}


def paddle_ocr_configured():
    packages = 'Lib/site-packages' if os.name == 'nt' else 'lib/python*/site-packages'
    return (
        PADDLE_PYTHON.is_file()
        and any(PADDLE_ENV.glob(f'{packages}/paddleocr/__init__.py'))
        and all((MODELS / model / filename).is_file()
                for model in (DETECTOR, RECOGNIZER) for filename in MODEL_FILES)
    )


def recognize_with_paddle(images):
    result = subprocess.run(
        [str(PADDLE_PYTHON), '-X', 'utf8', '-m', 'backend.paddle_ocr_worker'],
        cwd=TOOLS.parent,
        input=json.dumps([url.partition(',')[2] for url in images]),
        capture_output=True,
        encoding='utf-8',
        errors='replace',
        timeout=90,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    texts = json.loads(result.stdout)
    if not isinstance(texts, list) or len(texts) != len(images) or not all(isinstance(text, list) for text in texts):
        raise ValueError('PaddleOCR returned an invalid page list')
    return texts


def recognize_pages(pages):
    if not pages or not paddle_ocr_configured():
        return []
    try:
        return recognize_with_paddle(pages)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        log.warning('PaddleOCR недоступен (%s). Продолжаем по изображению.', type(error).__name__)
        return []


def prepare_document(path: Path, align=True):
    layout = []
    ext = path.suffix.lower()
    if ext not in FILE_TYPES:
        raise ValueError(SUPPORTED_FORMATS)
    size = path.stat().st_size
    if not size:
        raise ValueError('Файл пуст.')
    if size > MAX_BYTES:
        raise ValueError('Размер файла превышает 50 МБ.')
    images, text, scan_pages, scan_numbers = [], '', [], []
    page_texts = ['']
    is_text = ext in TEXT_TYPES
    if ext == '.pdf' or is_text:
        with (text_preview(path, MAX_PAGES) if is_text else fitz.open(path)) as pdf:
            if pdf.needs_pass:
                raise ValueError('PDF защищён паролем. Загрузите копию без пароля.')
            if not len(pdf):
                raise ValueError('В PDF нет страниц.')
            if len(pdf) > MAX_PAGES:
                raise ValueError(f'В PDF {len(pdf)} стр. Допустимо до {MAX_PAGES} страниц. Разделите файл на части.')
            # Send every page visually, including mixed text/scan PDFs. Never silently omit pages.
            page_texts = [page.get_text() for page in pdf]
            text = '\n\n'.join(page_texts).strip()
            for page in pdf:
                scale = min(2.0, 1600 / max(page.rect.width, page.rect.height))
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                image = prepare_image(Image.frombytes('RGB', (pix.width, pix.height), pix.samples))
                scanned = not page_texts[page.number].strip()
                image, changed = straighten(image) if align and scanned else (image, False)
                layout.append({'words': pdf_words(page), 'aligned': changed})
                url = image_url(image)
                images.append(url)
                if not page_texts[page.number].strip():
                    scan_pages.append(url)
                    scan_numbers.append(page.number + 1)
    else:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(path) as img:
                img.load()
                image = prepare_image(img)
                image, changed = straighten(image) if align else (image, False)
                layout.append({'words': [], 'aligned': changed})
                images.append(image_url(image))
                scan_pages.append(images[-1])
    # Keep page indices stable even when an OCR batch fails.
    recognized = [''] * len(images)
    indices = scan_numbers or [1]
    for start in range(0, len(scan_pages), 5):
        batch = recognize_pages(scan_pages[start:start+5])
        for number, words in zip(indices[start:], batch):
            layout[number-1]['words'] = words or []
            recognized[number-1] = '\n'.join(word[0] for word in words)
    ocr_text = '\n\n'.join(f'Страница {index}\n{value}' if scan_numbers else value
                            for index, value in enumerate(recognized, 1) if value.strip())
    return {'layout': layout, 'text': text, 'images': images, 'mode': 'text' if is_text else 'vision', 'ocr_text': ocr_text,
            'page_texts': page_texts, 'page_ocr': recognized,
            'ocr_engine': PADDLE_LABEL if ocr_text else None}
