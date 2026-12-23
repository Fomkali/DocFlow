import re
import math

import cv2
import fitz
import numpy as np
from PIL import Image


def straighten(image):
    """Correct perspective only when a large, distinct sheet boundary is visible."""
    if min(image.size) < 160:
        return image, False
    pixels = np.asarray(image)
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 40, 120)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
        polygon = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon) or cv2.contourArea(polygon) < gray.size * .42:
            continue
        points = polygon.reshape(4, 2).astype('float32')
        sums, diff = points.sum(axis=1), points[:, 0] - points[:, 1]
        corners = points[[sums.argmin(), diff.argmax(), sums.argmax(), diff.argmin()]]
        if len(np.unique(corners, axis=0)) < 4:
            continue
        sides = np.roll(corners, -1, axis=0) - corners
        if max(abs(sides[0, 1]), abs(sides[1, 0]), abs(sides[2, 1]), abs(sides[3, 0])) < 5:
            continue
        lengths = np.linalg.norm(sides, axis=1)
        w, h = round(float(max(lengths[::2]))), round(float(max(lengths[1::2])))
        target = np.float32([[0, 0], [w-1, 0], [w-1, h-1], [0, h-1]])
        matrix = cv2.getPerspectiveTransform(corners, target)
        return Image.fromarray(cv2.warpPerspective(pixels, matrix, (w, h))), True

    # For scans without borders use several near-horizontal text baselines.
    lines = cv2.HoughLinesP(edges, 1, np.pi / 360, 40, minLineLength=image.width // 6, maxLineGap=14)
    if lines is not None:
        angles = [math.degrees(math.atan2(y2-y1, x2-x1)) for x1,y1,x2,y2 in lines.reshape(-1, 4)]
        candidates = [angle for angle in angles if abs(angle) < 15]
        if len(candidates) >= 4:
            angle = float(np.median(candidates))
            if abs(angle) > .6 and np.median(np.abs(np.array(candidates) - angle)) < 1:
                return image.rotate(angle, Image.Resampling.BICUBIC, expand=True, fillcolor='white'), True
    return image, False


def pdf_words(page):
    area = page.rect
    words = []
    for x, y, right, bottom, text, *_ in page.get_text('words', sort=True):
        box = (fitz.Rect(x, y, right, bottom) * page.rotation_matrix) & area
        if not box.is_empty:
            words.append([text, box.x0/area.width, box.y0/area.height, box.x1/area.width, box.y1/area.height])
    return words


def locate(words, phrase):
    def normalize(text):
        return re.sub(r'[^а-яa-z0-9]', '', text.lower().replace('ё', 'е'))
    needle = normalize(phrase)
    if not needle:
        return []
    parts = [normalize(word[0]) for word in words]
    text = ''.join(parts)
    start = text.find(needle)
    if start < 0:
        return []
    spans = list(re.finditer(re.escape(needle), text))
    index = 0
    boxes = []
    offset = 0
    for part, word in zip(parts, words):
        while index < len(spans) and offset >= spans[index].end():
            index += 1
        if index == len(spans):
            break
        if offset + len(part) > spans[index].start():
            boxes.append(word[1:])
        offset += len(part)
    return boxes


def supported_value(value, evidence):
    """Keep token boundaries and decimal separators when comparing direct quotes."""
    def tokens(text):
        text = text.casefold().replace('ё', 'е')
        text = re.sub(r'(?<=\d)[ \u00a0\u202f](?=\d{3}(?!\d))', '', text)
        return re.findall(r'\d+(?:[.,]\d+)*|[a-zа-я]+', text.replace(',', '.'))
    value_tokens, quote_tokens = tokens(value), tokens(evidence)
    return bool(value_tokens) and any(
        quote_tokens[i:i + len(value_tokens)] == value_tokens
        for i in range(len(quote_tokens))
    )


def annotate(report, layout):
    from .amounts import amount_checks

    checks = report['checks']
    checks.extend(amount_checks(layout))
    for check in checks + report['inconsistencies']:
        for phrase in (check.get('evidence'), check.get('value')):
            for index, page in enumerate(layout):
                if index != check.get('page', index):
                    continue
                boxes = locate(page['words'], phrase or '')
                if boxes:
                    check.update(page=index, boxes=boxes)
                    break
            if check.get('boxes'):
                break
    # Keep model claims separate from matches in the document text.
    for check in checks:
        if check['key'] == 'calculation' or check.get('status') != 'ok':
            continue
        evidence = check.get('evidence') or ''
        value = check.get('value') or ''
        page = check.get('page')
        source = ' '.join(word[0] for word in layout[page]['words']) if page is not None else ''
        if not supported_value(evidence, source) or not supported_value(value, evidence):
            check['status'] = 'review'
            check['message'] = 'Сверьте значение и цитату с оригиналом. Точное совпадение не найдено.'
    report['pages'] = [{'aligned': page['aligned']} for page in layout]
    report['summary'] = {key: sum(c['status'] == key for c in checks) for key in ('ok', 'issue', 'review')}
