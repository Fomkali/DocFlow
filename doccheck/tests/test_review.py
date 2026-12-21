import pytest
from PIL import Image, ImageDraw

from backend.amounts import amount_checks
from backend.pages import annotate, straighten


@pytest.mark.parametrize('line, status', [
    ('48 000 (восемьдесят четыре тысячи) рублей', 'issue'),
    ('1 002 500,04 (один миллион две тысячи пятьсот рублей 04 копейки)', 'ok'),
    ('2 шт. × 25,50 = 51 ₽', 'ok'),
    ('20% от 500 = 100 ₽', 'ok'),
    ('100 + 200 + 50 = 340 ₽', 'issue'),
    ('3 * 500 = 1700 руб.', 'issue'),
])
def test_numbers(line, status):
    checks = list(amount_checks([{'words': [[line, 0, 0, 1, 1]]}]))
    assert len(checks) == 1
    assert checks[0]['status'] == status


def test_second_page_highlight():
    report = dict(checks=[], inconsistencies=[])
    layout = [
        dict(aligned=False, words=[]),
        dict(aligned=False, words=[['3 × 500 = 1800 ₽', .1, .1, .8, .2]])
    ]
    annotate(report, layout)
    assert report['checks'][0]['page'] == 1
    assert report['checks'][0]['boxes'] == [[.1, .1, .8, .2]]


def test_straighten():
    image = Image.new('RGB', (800, 1000), 'black')
    ImageDraw.Draw(image).polygon([(30,20),(760,90),(700,930),(60,880)],fill='white')
    fixed, changed = straighten(image)
    assert changed and fixed.width < image.width
    scan = Image.new('RGB', image.size, 'white')
    for y in range(50, 900, 50):
        ImageDraw.Draw(scan).line((50,y,700,y),fill='black',width=3)
    assert not straighten(scan)[1]
    assert straighten(scan.rotate(5, fillcolor='white'))[1]
