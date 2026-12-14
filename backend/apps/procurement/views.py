from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status, viewsets
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from apps.organizations.models import Membership
from apps.organizations.permissions import ( IsActiveOrganizationMember, HasOrganizationRole)
from apps.procurement.models import PurchaseOrder, PurchaseOrderItem
from apps.procurement.services import receive_purchase_order, create_purchase_order, update_draft_purchase_order, cancel_purchase_order
from django.db.models import Q, Prefetch
from rest_framework import mixins, status, viewsets
from rest_framework.pagination import PageNumberPagination
from rest_framework.viewsets import GenericViewSet
from apps.procurement.serializers import ( PurchaseOrderListSerializer, PurchaseOrderDetailSerializer, PurchaseOrderCreateSerializer,  GoodsReceiptCreateSerializer, GoodsReceiptResponseSerializer, PurchaseOrderUpdateSerializer, PurchaseOrderCancellationSerializer,)

class GoodsReceiptViewSet(viewsets.GenericViewSet):
    permission_classes = [ IsAuthenticated, IsActiveOrganizationMember, HasOrganizationRole, ]

    role_permissions = {
        "create": { Membership.Role.OWNER, Membership.Role.MANAGER, Membership.Role.INVENTORY, },
    }

    serializer_class = GoodsReceiptCreateSerializer

    @property
    def organization(self):
        return self.request.organization_membership.organization

    def create(self, request, *args, **kwargs):
        # Resolve the purchase order within the active organization.
        purchase_order = PurchaseOrder.objects.filter( id=self.kwargs["purchase_order_id"], organization=self.organization, ).first()

        if purchase_order is None:
            raise DRFValidationError( {"purchase_order": "Purchase order does not exist."} )

        # Validate request body.
        input_serializer = self.get_serializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)

        # Read the optional idempotency key from the HTTP header.
        idempotency_key = request.headers.get("Idempotency-Key")

        if idempotency_key is not None:
            idempotency_key = idempotency_key.strip()

            if not idempotency_key:
                raise DRFValidationError( {"Idempotency-Key": "This header cannot be empty."} )

            if len(idempotency_key) > 128:
                raise DRFValidationError( {"Idempotency-Key": "Maximum length is 128 characters."} )

        try:
            receipt, created = receive_purchase_order(
                purchase_order_id=purchase_order.id,
                received_by=request.user,
                items=input_serializer.validated_data["items"],
                supplier_reference=input_serializer.validated_data["supplier_reference"],
                notes=input_serializer.validated_data["notes"],
                idempotency_key=idempotency_key,
                return_created=True,
            )

        except DjangoValidationError as exc:
            raise DRFValidationError(exc.messages)

        # Load related receipt items efficiently for the response.
        receipt = ( receipt.__class__.objects .prefetch_related("items") .get(id=receipt.id))
        response_serializer = GoodsReceiptResponseSerializer( receipt, context=self.get_serializer_context(), )
        response_status = (
            status.HTTP_201_CREATED
            if created
            else status.HTTP_200_OK
        )

        return Response(
            response_serializer.data,
            status=response_status,
        )

class PurchaseOrderPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class PurchaseOrderViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    GenericViewSet,
):
    permission_classes = [
        IsAuthenticated,
        IsActiveOrganizationMember,
        HasOrganizationRole,
    ]

    pagination_class = PurchaseOrderPagination

    role_permissions = {
        "list": [
            Membership.Role.OWNER,
            Membership.Role.MANAGER,
            Membership.Role.SALES,
            Membership.Role.INVENTORY,
        ],
        "retrieve": [
            Membership.Role.OWNER,
            Membership.Role.MANAGER,
            Membership.Role.SALES,
            Membership.Role.INVENTORY,
        ],
        "create": [
            Membership.Role.OWNER,
            Membership.Role.MANAGER,
        ],
        "partial_update": [
            Membership.Role.OWNER,
            Membership.Role.MANAGER,
        ],
        "cancel": [
            Membership.Role.OWNER,
            Membership.Role.MANAGER,
        ],
    }

    @property
    def organization(self):
        return self.request.organization_membership.organization

    def get_queryset(self):
        queryset = (
            PurchaseOrder.objects
            .filter(
                organization_id=self.kwargs["organization_id"],
            )
            .select_related("supplier", "created_by")
        )

        if self.action == "list":
            queryset = queryset.prefetch_related("items")

            status_filter = self.request.query_params.get("status")

            if status_filter:
                queryset = queryset.filter(status=status_filter)

            search = self.request.query_params.get("search")

            if search:
                queryset = queryset.filter(
                    Q(order_number__icontains=search)
                    | Q(supplier__name__icontains=search)
                )

        elif self.action == "retrieve":
            queryset = queryset.prefetch_related(
                Prefetch(
                    "items",
                    queryset=(
                        PurchaseOrderItem.objects
                        .select_related("variant", "variant__product")
                    ),
                )
            )

        return queryset

    def get_serializer_class(self):
        if self.action == "create":
            return PurchaseOrderCreateSerializer

        if self.action == "partial_update":
            return PurchaseOrderUpdateSerializer

        if self.action == "retrieve":
            return PurchaseOrderDetailSerializer

        if self.action == "cancel":
            return PurchaseOrderCancellationSerializer

        return PurchaseOrderListSerializer

    def list(self, request, *args, **kwargs):
        allowed_statuses = {
            choice[0]
            for choice in PurchaseOrder.Status.choices
        }

        status_filter = request.query_params.get("status")

        if status_filter and status_filter not in allowed_statuses:
            return Response(
                {
                    "status": [
                        f"Invalid status. Allowed values: "
                        f"{', '.join(sorted(allowed_statuses))}."
                    ]
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        return super().list(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        input_serializer = self.get_serializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)

        validated_data = input_serializer.validated_data

        try:
            purchase_order = create_purchase_order(
                organization=self.organization,
                created_by=request.user,
                supplier_id=validated_data["supplier_id"],
                items=validated_data["items"],
                expected_delivery_date=validated_data.get(
                    "expected_delivery_date"
                ),
                notes=validated_data.get("notes", ""),
            )

        except DjangoValidationError as exc:
            raise DRFValidationError(exc.messages)

        # Load related objects for the response.
        purchase_order = (
            PurchaseOrder.objects
            .filter(
                id=purchase_order.id,
                organization=self.organization,
            )
            .select_related("supplier", "created_by")
            .prefetch_related(
                Prefetch(
                    "items",
                    queryset=(
                        PurchaseOrderItem.objects
                        .select_related("variant", "variant__product")
                    ),
                )
            )
            .get()
        )

        response_serializer = PurchaseOrderDetailSerializer(
            purchase_order,
            context=self.get_serializer_context(),
        )

        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED,
        )

    def partial_update(self, request, *args, **kwargs):
        # Retrieve the PO through the tenant-scoped queryset.
        purchase_order = self.get_object()

        # Validate the incoming PATCH data.
        input_serializer = self.get_serializer(
            data=request.data,
            partial=True,
        )
        input_serializer.is_valid(raise_exception=True)

        try:
            updated_purchase_order = update_draft_purchase_order(
                organization=self.organization,
                purchase_order_id=purchase_order.id,
                updated_by=request.user,
                validated_data=input_serializer.validated_data,
            )

        except DjangoValidationError as exc:
            raise DRFValidationError(exc.messages)

        # Reload related objects for the response.
        updated_purchase_order = (
            PurchaseOrder.objects
            .filter(
                id=updated_purchase_order.id,
                organization=self.organization,
            )
            .select_related("supplier", "created_by")
            .prefetch_related(
                Prefetch(
                    "items",
                    queryset=(
                        PurchaseOrderItem.objects
                        .select_related("variant", "variant__product")
                    ),
                )
            )
            .get()
        )

        response_serializer = PurchaseOrderDetailSerializer(
            updated_purchase_order,
            context=self.get_serializer_context(),
        )

        return Response(
            response_serializer.data,
            status=status.HTTP_200_OK,
        )

    def cancel(self, request, *args, **kwargs):
        purchase_order = self.get_object()

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            cancel_purchase_order(
                organization=self.organization,
                purchase_order_id=purchase_order.id,
                cancelled_by=request.user,
                reason=serializer.validated_data["reason"],
            )
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise DRFValidationError(exc.message_dict)
            raise DRFValidationError(exc.messages)

        purchase_order = (
            PurchaseOrder.objects
            .filter(
                id=purchase_order.id,
                organization=self.organization,
            )
            .select_related(
                "supplier",
                "created_by",
                "cancelled_by",
            )
            .prefetch_related(
                "items__variant__product",
            )
            .get()
        )

        response_serializer = PurchaseOrderDetailSerializer(
            purchase_order,
            context=self.get_serializer_context(),
        )

        return Response(
            response_serializer.data,
            status=status.HTTP_200_OK,
        )