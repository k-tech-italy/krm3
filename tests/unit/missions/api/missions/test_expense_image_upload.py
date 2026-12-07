"""The frontend sends the expense attachment as a base64 data URL in the JSON payload."""

import base64

import pytest
from rest_framework.reverse import reverse
from testutils.factories import (
    DocumentTypeFactory,
    ExpenseCategoryFactory,
    ExpenseFactory,
    MissionFactory,
    PaymentCategoryFactory,
)

from krm3.core.models import Expense

CONTENT = b'%PDF-1.4 receipt'
DATA_URL = f'data:application/pdf;base64,{base64.b64encode(CONTENT).decode()}'


def _payload(mission, **extra):
    return {
        'mission': mission.pk,
        'day': mission.from_date.isoformat(),
        'amountCurrency': '10.00',
        'currency': 'EUR',
        'category': ExpenseCategoryFactory().pk,
        'documentType': DocumentTypeFactory().pk,
        'paymentType': PaymentCategoryFactory().pk,
        **extra,
    }


def test_create_with_data_url_image(api_client, admin_user, private_media):
    mission = MissionFactory()

    response = api_client(user=admin_user).post(
        reverse('missions-api:expense-list'), _payload(mission, image=DATA_URL), format='json'
    )

    assert response.status_code == 201, response.data
    expense = Expense.objects.get(mission=mission)
    assert expense.image.name.endswith('.pdf')
    with expense.image.open('rb') as f:
        assert f.read() == CONTENT


@pytest.mark.parametrize(
    'image',
    [
        pytest.param('data:application/pdf;base64,not*base64', id='bad-base64'),
        pytest.param('data:application/pdf;base64,', id='empty'),
        pytest.param('just a string', id='not-a-data-url'),
    ],
)
def test_create_with_invalid_image_is_400(api_client, admin_user, private_media, image):
    mission = MissionFactory()

    response = api_client(user=admin_user).post(
        reverse('missions-api:expense-list'), _payload(mission, image=image), format='json'
    )

    assert response.status_code == 400
    assert 'image' in response.json()
    assert not Expense.objects.filter(mission=mission).exists()


def test_update_resending_current_image_url_keeps_it(api_client, admin_user, private_media, expense_image):
    expense = ExpenseFactory(image=expense_image)
    client = api_client(user=admin_user)
    url = reverse('missions-api:expense-detail', args=[expense.pk])
    current = client.get(url).json()['image']
    name = Expense.objects.get(pk=expense.pk).image.name

    response = client.patch(url, {'image': current, 'detail': 'changed'}, format='json')

    assert response.status_code == 200, response.data
    expense.refresh_from_db()
    assert expense.detail == 'changed'
    assert expense.image.name == name


def test_create_with_photo_sized_image(api_client, admin_user, private_media):
    """A phone photo is a few MB, more than Django's default 2.5 MB request body limit once base64-encoded."""
    mission = MissionFactory()
    content = b'x' * 4_000_000
    image = f'data:image/jpeg;base64,{base64.b64encode(content).decode()}'

    response = api_client(user=admin_user).post(
        reverse('missions-api:expense-list'), _payload(mission, image=image), format='json'
    )

    assert response.status_code == 201, response.content[:200]
    assert Expense.objects.get(mission=mission).image.size == len(content)
