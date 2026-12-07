"""The reimbursement amount of an expense can be set through the API only with view_any/manage_any_expense."""

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from rest_framework.reverse import reverse
from testutils.factories import (
    DocumentTypeFactory,
    ExpenseCategoryFactory,
    ExpenseFactory,
    MissionFactory,
    PaymentCategoryFactory,
    ResourceFactory,
)

from krm3.core.models import Expense

PERMISSION_MATRIX = [
    pytest.param((), False, id='no-permission'),
    pytest.param(('view_any_expense',), True, id='view-only'),
    pytest.param(('manage_any_expense',), True, id='manager'),
]


def _owner(regular_user, *codenames):
    regular_user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
    user = get_user_model().objects.get(id=regular_user.id)  # invalidate the permission cache
    ResourceFactory(user=user)
    return user


@pytest.mark.parametrize(('perms', 'allowed'), PERMISSION_MATRIX)
def test_create_with_reimbursement_amount(api_client, regular_user, perms, allowed):
    user = _owner(regular_user, *perms)
    mission = MissionFactory(resource=user.resource)
    payload = {
        'mission': mission.pk,
        'day': mission.from_date.isoformat(),
        'amountCurrency': '10.00',
        'currency': 'EUR',
        'category': ExpenseCategoryFactory().pk,
        'documentType': DocumentTypeFactory().pk,
        'paymentType': PaymentCategoryFactory().pk,
        'amountReimbursement': '7.50',
    }

    response = api_client(user=user).post(reverse('missions-api:expense-list'), payload, format='json')

    if allowed:
        assert response.status_code == 201, response.data
        assert Expense.objects.get(mission=mission).amount_reimbursement == Decimal('7.50')
    else:
        assert response.status_code == 400
        assert 'amountReimbursement' in response.json()
        assert not Expense.objects.filter(mission=mission).exists()


@pytest.mark.parametrize(('perms', 'allowed'), PERMISSION_MATRIX)
def test_update_reimbursement_amount(api_client, regular_user, perms, allowed):
    user = _owner(regular_user, *perms)
    expense = ExpenseFactory(mission=MissionFactory(resource=user.resource), amount_reimbursement=None)

    response = api_client(user=user).patch(
        reverse('missions-api:expense-detail', args=[expense.pk]), {'amountReimbursement': '3.00'}, format='json'
    )

    assert response.status_code == (200 if allowed else 400), response.data
    expense.refresh_from_db()
    assert expense.amount_reimbursement == (Decimal('3.00') if allowed else None)


def test_update_without_reimbursement_amount_keeps_it(api_client, regular_user):
    user = _owner(regular_user)
    expense = ExpenseFactory(mission=MissionFactory(resource=user.resource), amount_reimbursement=Decimal('4.00'))

    response = api_client(user=user).patch(
        reverse('missions-api:expense-detail', args=[expense.pk]), {'detail': 'changed'}, format='json'
    )

    assert response.status_code == 200, response.data
    expense.refresh_from_db()
    assert expense.amount_reimbursement == Decimal('4.00')
