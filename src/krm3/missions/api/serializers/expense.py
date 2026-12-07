import base64
import binascii
import mimetypes
import re
import typing

from cryptography.fernet import InvalidToken
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from krm3.core.models import DocumentType, Expense, ExpenseCategory, PaymentCategory
from krm3.utils.serializers import ModelDefaultSerializerMetaclass, PrivateMediaFileField


def token_validator(value: str) -> None:
    try:
        settings.FERNET_KEY.decrypt(f'gAAAAA{value}').decode()
    except InvalidToken:
        raise serializers.ValidationError('OTP is invalid')


class ExpenseCategorySerializer(metaclass=ModelDefaultSerializerMetaclass):
    # the title prefixed by the ancestors' ones ('Parent:Child'); '__str__' does not survive the camelCase renderer
    full_title = serializers.CharField(source='__str__', read_only=True)

    class Meta:
        model = ExpenseCategory
        fields = ['id', '__str__', 'title', 'full_title', 'active', 'parent']


class PaymentCategorySerializer(metaclass=ModelDefaultSerializerMetaclass):
    full_title = serializers.CharField(source='__str__', read_only=True)

    class Meta:
        model = PaymentCategory
        fields = ['id', '__str__', 'title', 'full_title', 'active', 'parent']


class DocumentTypeSerializer(metaclass=ModelDefaultSerializerMetaclass):
    class Meta:
        model = DocumentType
        fields = ['id', '__str__', 'title', 'active', 'default']


class ExpenseSerializer(metaclass=ModelDefaultSerializerMetaclass):
    category = ExpenseCategorySerializer()
    document_type = DocumentTypeSerializer()
    payment_type = PaymentCategorySerializer()
    image = PrivateMediaFileField(url_field='image_url', required=False, allow_null=True)
    mission_title = serializers.CharField(source='mission.title', read_only=True, allow_null=True)
    resource_name = serializers.SerializerMethodField()

    class Meta:
        model = Expense
        fields = '__all__'
        read_only_fields = ['amount_base']

    def get_resource_name(self, obj: Expense) -> str:
        resource = obj.mission.resource
        return f'{resource.first_name} {resource.last_name}'


REIMBURSEMENT_PERMISSIONS = ('core.view_any_expense', 'core.manage_any_expense')

DATA_URL_RE = re.compile(r'^data:(?P<mime>[\w.+-]+/[\w.+-]+)?(;[^,;]*)*;base64,(?P<data>.*)$', re.DOTALL)


class DataURLFileField(PrivateMediaFileField):
    """File field accepting a base64 data URL (`data:<mime>;base64,...`), as the frontend sends it in JSON.

    Uploaded files are accepted as usual. A string other than a data URL is accepted only when it is the
    URL of the record's current file, which the frontend sends back unchanged: the file is then left as it is.
    It is rendered as its authenticated URL (see `PrivateMediaFileField`).
    """

    default_error_messages: typing.ClassVar[dict[str, str]] = {
        'invalid_data_url': _('The file must be sent as a base64 data URL.'),
    }

    def to_internal_value(self, data: typing.Any) -> typing.Any:
        if not isinstance(data, str):
            return super().to_internal_value(data)
        if match := DATA_URL_RE.match(data):
            try:
                content = base64.b64decode(match['data'], validate=True)
            except (binascii.Error, ValueError):
                self.fail('invalid_data_url')
            if not content:
                self.fail('empty')
            extension = mimetypes.guess_extension(match['mime'] or '') or ''
            return ContentFile(content, name=f'expense{extension}')
        instance = getattr(self.parent, 'instance', None)
        current_url = getattr(instance, self.url_field, None) if instance is not None else None
        if current_url and data.endswith(current_url):
            raise serializers.SkipField
        self.fail('invalid_data_url')  # raises
        return None


class ExpenseCreateSerializer(serializers.ModelSerializer):
    image = DataURLFileField(url_field='image_url', required=False, allow_null=True)
    # write-only: the create/update response keeps its fields; only these permissions may set it
    amount_reimbursement = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True, write_only=True
    )

    def validate_amount_reimbursement(self, value: typing.Any) -> typing.Any:
        request = self.context.get('request')
        if request is not None and not any(request.user.has_perm(perm) for perm in REIMBURSEMENT_PERMISSIONS):
            raise serializers.ValidationError(_('You are not allowed to set the reimbursement amount'))
        return value

    def validate(self, attrs: dict[str, typing.Any]) -> dict[str, typing.Any]:
        # only expense managers can add (or move) expenses to missions of other resources
        request = self.context.get('request')
        mission = attrs.get('mission')
        if (
            mission is not None
            and request is not None
            and not request.user.has_perm('core.manage_any_expense')
            and mission.resource.user_id != request.user.pk
        ):
            raise serializers.ValidationError({'mission': [_('You can only add expenses to your own missions')]})

        instance = self.instance or Expense()
        for attr, value in attrs.items():
            setattr(instance, attr, value)
        try:
            instance.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict)
        return attrs

    class Meta:
        model = Expense
        fields = (
            'mission',
            'day',
            'amount_currency',
            'currency',
            'detail',
            'category',
            'document_type',
            'payment_type',
            'image',
            'amount_reimbursement',
        )


class ExpenseExportSerializer(serializers.ModelSerializer):
    # the export copies the image files: it needs their storage path, not a URL
    image = serializers.FileField(use_url=False, read_only=True)

    class Meta:
        model = Expense
        fields = '__all__'
        read_only_fields = ['amount_base']


class ExpenseRetrieveSerializer(serializers.ModelSerializer):
    otp = serializers.SerializerMethodField()

    @staticmethod
    def get_otp(obj: Expense) -> object:  # noqa: D102
        return obj.get_otp()

    class Meta:
        model = Expense
        fields = ['otp']
