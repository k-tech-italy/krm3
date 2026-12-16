"""Expense and payment categories are sent with their full title ('Parent:Child')."""

import pytest
from rest_framework.reverse import reverse
from testutils.factories import ExpenseCategoryFactory, ExpenseFactory, PaymentCategoryFactory


@pytest.mark.parametrize(
    ('factory', 'url_name'),
    [
        pytest.param(ExpenseCategoryFactory, 'missions-api:expensecategory-detail', id='expense-category'),
        pytest.param(PaymentCategoryFactory, 'missions-api:paymentcategory-detail', id='payment-category'),
    ],
)
def test_category_full_title(api_client, regular_user, factory, url_name):
    child = factory(title='Train', parent=factory(title='Travel'))

    response = api_client(user=regular_user).get(reverse(url_name, args=[child.pk]))

    assert response.status_code == 200, response.data
    assert response.json()['fullTitle'] == 'Travel:Train'


def test_mission_expenses_full_titles(api_client, admin_user):
    expense = ExpenseFactory(
        category=ExpenseCategoryFactory(title='Train', parent=ExpenseCategoryFactory(title='Travel')),
        payment_type=PaymentCategoryFactory(title='Visa', parent=PaymentCategoryFactory(title='Card')),
    )

    response = api_client(user=admin_user).get(reverse('missions-api:mission-detail', args=[expense.mission_id]))

    assert response.status_code == 200, response.data
    data = response.json()['expenses'][0]
    assert data['category']['fullTitle'] == 'Travel:Train'
    assert data['paymentType']['fullTitle'] == 'Card:Visa'
