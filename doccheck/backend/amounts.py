import re
from itertools import chain
from decimal import Decimal, ROUND_HALF_UP, localcontext

SMALL = 'ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать'
VALUES = {name: n for n, name in enumerate(SMALL.split())}
VALUES.update(одна=1, две=2)
VALUES.update({word: n*10 for n, word in enumerate('двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто'.split(), 2)})
VALUES.update({word: n*100 for n, word in enumerate('сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот'.split(), 1)})
SCALES = {word: scale for scale, names in [
    (1000, 'тысяча тысячи тысяч'), (10**6, 'миллион миллиона миллионов'),
    (10**9, 'миллиард миллиарда миллиардов')] for word in names.split()}
NUMBER = r'(?:\d{1,3}(?:\s\d{3}){1,4}|\d{1,15})(?:[,.]\d{1,2})?'
# OCR can mix Latin letters into the currency marker or read «б» as «6».
# Only the abbreviated currency token tolerates these substitutions.
RUB = r'(?:₽|руб(?:лей|ля|ль)|[рp][уy][б6]\.?(?!\w))'
PAIR = re.compile(rf'(?<![\d.,])({NUMBER})\s*{RUB}?\s*\(([а-яё\s-]{{2,200}}?)(?:\s+{RUB})?(?:\s+(\d{{1,2}})\s*коп\w*\.?)?\)\s*{RUB}?', re.I)
SPELLED = re.compile(
    rf'(?<![\d.,])({NUMBER})\s*{RUB}\s*,?\s*прописью\s*[:\-]?\s*'
    rf'([а-яё -]{{2,160}}?)\s+{RUB}(?!\w)(?:\s+(\d{{1,2}})\s*коп\w*\.?)?', re.I)
PRODUCT = re.compile(rf'(?<![\d.,])({NUMBER})\s*(?:шт\.?)?\s*(?:[xх×*]|\bпо\b)\s*({NUMBER})\s*{RUB}?\s*=\s*({NUMBER})\s*{RUB}(?!\w)', re.I)

PERCENT = re.compile(rf'(?<![\d.,])({NUMBER})\s*%\s*от\s*({NUMBER})\s*{RUB}?\s*=\s*({NUMBER})\s*{RUB}(?!\w)', re.I)
ADDITION = re.compile(rf'(?<![\d.,])({NUMBER}(?:\s*{RUB}?\s*\+\s*{NUMBER}){{1,30}})\s*{RUB}?\s*=\s*({NUMBER})\s*{RUB}(?!\w)', re.I)


def in_words(text):
    total = group = 0
    limit = 1000
    scale_limit = 10**12
    for word in text.lower().split():
        if word in SCALES:
            scale = SCALES[word]
            if scale >= scale_limit or (not group and total):
                return None
            total += (group or 1) * scale
            scale_limit, group, limit = scale, 0, 1000
        else:
            value = VALUES.get(word)
            if value is None or value >= limit or (value == 0 and text.strip().lower() != 'ноль'):
                return None
            group += value
            limit = 100 if value >= 100 else 10 if value >= 20 else 0
    return total + group


def number(value):
    return Decimal(''.join(value.split()).replace(',', '.'))


def money(value):
    return f'{value:,.2f}'.replace(',', ' ').replace('.', ',') + ' ₽'


def comparisons(text):
    for match in chain(PAIR.finditer(text), SPELLED.finditer(text)):
        digits, words, cents = match.groups()
        amount = in_words(words)
        if amount is not None and ('руб' in match[0].lower() or '₽' in match[0]):
            yield 'Сумма прописью', match[0], number(digits), Decimal(amount) + Decimal(cents or 0)/100
    with localcontext() as context:
        context.prec = 40
        for pattern, label in [(PRODUCT, 'Количество × цена'), (PERCENT, 'Процент от суммы')]:
            for match in pattern.finditer(text):
                count, price, printed = map(number, match.groups())
                calculated = count * price
                if pattern is PERCENT:
                    calculated /= 100
                yield label, match[0], printed, calculated.quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
        for match in ADDITION.finditer(text):
            terms, printed = match.groups()
            yield 'Сложение сумм', match[0], number(printed), sum(map(number, re.findall(NUMBER, terms)))


def amount_checks(layout):
    for page, data in enumerate(layout):
        text = ' '.join(word[0] for word in data['words'])
        for label, evidence, actual, expected in comparisons(text):
            delta = abs(actual - expected)
            yield {'key': 'calculation', 'label': label, 'page': page, 'evidence': evidence,
                   'status': 'issue' if delta else 'ok', 'value': money(actual) + ' / ' + money(expected),
                   'message': 'Расхождение на ' + money(delta) if delta else 'Суммы совпадают.'}
