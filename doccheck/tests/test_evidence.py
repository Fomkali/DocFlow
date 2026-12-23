import pytest
from backend.amounts import amount_checks
from backend.pages import annotate


@pytest.mark.parametrize('value,quote,source,status', [
    ('инженер', 'на должность инженера', 'Прошу принять меня на работу.', 'review'),
    ('48 000', 'Стоимость 84 000 руб.', 'Стоимость 84 000 руб.', 'review'),
    ('84', '84', 'Номер 1845', 'review'),
    ('1 000', '1 000', 'Сумма 10,00', 'review'),
    ('48 000', 'Цена 48000', 'Цена 48 000 руб.', 'ok'),
    ('Клен', 'ООО «Клён»', 'Адресат ООО «Клён»', 'ok'),
    ('Иванов', 'Иванов', '', 'review'),
])
def test_report_checks_source(value, quote, source, status):
    report = dict(checks=[dict(key='field', status='ok', value=value, evidence=quote)],
                  inconsistencies=[])
    annotate(report, [dict(words=[[source, 0, 0, 1, 1]], aligned=False)])
    assert report['checks'][0]['status'] == status
    assert report['summary'][status] == 1


@pytest.mark.parametrize('text,expected', [
    ('7 шт. × 249 руб. = 1743 ру6.', 'ok'),
    ('6 шт. × 284 ру6. = 1704 pуб.', 'ok'),
    ('3 шт. × 210 рy6. = 620 ру6.', 'issue'),
    ('10 шт. по 200 руб. = 1500 руб.', 'issue'),
    ('10 шт. по 200 руб. = 2000 руб.', 'ok'),
    ('48 000 рублей, прописью восемьдесят четыре тысячи рублей', 'issue'),
    ('48 000 рублей, прописью сорок восемь тысяч рублей', 'ok'),
])
def test_extra_amount_formats(text, expected):
    result = list(amount_checks([{'words': [[text, 0, 0, 1, 1]]}]))
    assert [row['status'] for row in result] == [expected]

