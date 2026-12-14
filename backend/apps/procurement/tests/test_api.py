from decimal import Decimal
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from apps.organizations.models import Organization, Membership
from apps.products.models import Product, ProductVariant
from apps.inventory.models import InventoryBalance, StockMovement
from apps.procurement.models import ( Supplier, PurchaseOrder, PurchaseOrderItem, GoodsReceipt, GoodsReceiptItem)
from apps.procurement.services import submit_purchase_order, receive_purchase_order
from django.utils import timezone

User = get_user_model()

class GoodsReceiptAPITests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="api-receiver@example.com",
            password="TestPassword123!",
        )

        self.organization = Organization.objects.create(
            name="API Electronics",
            slug="api-electronics",
        )

        self.membership = Membership.objects.create(
            organization=self.organization,
            user=self.user,
            role=Membership.Role.INVENTORY,
        )

        self.supplier = Supplier.objects.create(
            organization=self.organization,
            name="API Supplier",
        )

        self.product = Product.objects.create(
            organization=self.organization,
            name="API Laptop",
        )

        self.variant = ProductVariant.objects.create(
            organization=self.organization,
            product=self.product,
            name="API Laptop Variant",
            sku="API-LAPTOP-001",
            unit=ProductVariant.Unit.PIECE,
            cost_price=Decimal("50000.00"),
            selling_price=Decimal("60000.00"),
        )

        self.purchase_order = PurchaseOrder.objects.create(
            organization=self.organization,
            supplier=self.supplier,
            created_by=self.user,
        )

        self.order_item = PurchaseOrderItem.objects.create(
            purchase_order=self.purchase_order,
            variant=self.variant,
            quantity_ordered=Decimal("10.000"),
            unit_cost=Decimal("50000.00"),
        )

        self.purchase_order = submit_purchase_order(
            self.purchase_order.id
        )

        self.url = reverse(
            "goods-receipt-create",
            kwargs={
                "organization_id": self.organization.id,
                "purchase_order_id": self.purchase_order.id,
            },
        )

        self.payload = {
            "items": [
                {
                    "purchase_order_item_id": str(self.order_item.id),
                    "quantity_received": "4.000",
                    "quantity_damaged": "1.000",
                }
            ],
            "supplier_reference": "API-DELIVERY-001",
            "notes": "Initial API delivery",
        }

        self.client.force_authenticate(user=self.user)

    def test_inventory_member_can_create_receipt(self):
        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertEqual(GoodsReceipt.objects.count(), 1)

        receipt = GoodsReceipt.objects.get()

        self.assertEqual(
            receipt.purchase_order_id,
            self.purchase_order.id,
        )

        self.assertEqual(response.data["id"], str(receipt.id))
        self.assertEqual(len(response.data["items"]), 1)

        self.assertEqual(
            response.data["items"][0]["quantity_accepted"],
            "3.000",
        )

        balance = InventoryBalance.objects.get(
            organization=self.organization,
            variant=self.variant,
        )

        self.assertEqual(
            balance.quantity_on_hand,
            Decimal("4.000"),
        )

        self.assertEqual(
            balance.quantity_damaged,
            Decimal("1.000"),
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.status,
            PurchaseOrder.Status.PARTIALLY_RECEIVED,
        )

    def test_owner_can_create_receipt(self):
        self.membership.role = Membership.Role.OWNER
        self.membership.save(update_fields=["role"])

        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

    def test_manager_can_create_receipt(self):
        self.membership.role = Membership.Role.MANAGER
        self.membership.save(update_fields=["role"])

        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

    def test_sales_member_cannot_create_receipt(self):
        self.membership.role = Membership.Role.SALES
        self.membership.save(update_fields=["role"])

        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.assertEqual(GoodsReceipt.objects.count(), 0)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_unauthenticated_user_cannot_create_receipt(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertIn(
            response.status_code,
            [
                status.HTTP_401_UNAUTHORIZED,
                status.HTTP_403_FORBIDDEN,
            ],
        )

        self.assertEqual(GoodsReceipt.objects.count(), 0)

    def test_inactive_membership_cannot_create_receipt(self):
        self.membership.is_active = False
        self.membership.save(update_fields=["is_active"])

        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.assertEqual(GoodsReceipt.objects.count(), 0)

    def test_purchase_order_from_another_organization_is_not_accessible(self):
        other_user = User.objects.create_user(
            email="other-api-user@example.com",
            password="TestPassword123!",
        )

        other_organization = Organization.objects.create(
            name="Other API Electronics",
            slug="other-api-electronics",
        )

        other_supplier = Supplier.objects.create(
            organization=other_organization,
            name="Other Supplier",
        )

        other_product = Product.objects.create(
            organization=other_organization,
            name="Other Laptop",
        )

        other_variant = ProductVariant.objects.create(
            organization=other_organization,
            product=other_product,
            name="Other Laptop Variant",
            sku="OTHER-API-LAPTOP-001",
            unit=ProductVariant.Unit.PIECE,
            cost_price=Decimal("40000.00"),
            selling_price=Decimal("50000.00"),
        )

        other_purchase_order = PurchaseOrder.objects.create(
            organization=other_organization,
            supplier=other_supplier,
            created_by=other_user,
        )

        PurchaseOrderItem.objects.create(
            purchase_order=other_purchase_order,
            variant=other_variant,
            quantity_ordered=Decimal("5.000"),
            unit_cost=Decimal("40000.00"),
        )

        submit_purchase_order(other_purchase_order.id)

        response = self.client.post(
            reverse(
                "goods-receipt-create",
                kwargs={
                    "organization_id": self.organization.id,
                    "purchase_order_id": other_purchase_order.id,
                },
            ),
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(GoodsReceipt.objects.count(), 0)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_invalid_payload_is_rejected(self):
        response = self.client.post(
            self.url,
            {"items": []},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(GoodsReceipt.objects.count(), 0)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_idempotent_retry_does_not_create_duplicate_receipt(self):
        response_one = self.client.post(
            self.url,
            self.payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY="api-receipt-001",
        )

        response_two = self.client.post(
            self.url,
            self.payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY="api-receipt-001",
        )

        self.assertEqual(
            response_one.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertEqual(
            response_two.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(
            response_one.data["id"],
            response_two.data["id"],
        )

        self.assertEqual(GoodsReceipt.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_idempotency_key_with_different_payload_is_rejected(self):
        first_response = self.client.post(
            self.url,
            self.payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY="api-receipt-002",
        )

        changed_payload = {
            **self.payload,
            "notes": "Different request",
        }

        second_response = self.client.post(
            self.url,
            changed_payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY="api-receipt-002",
        )

        self.assertEqual(
            first_response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertEqual(
            second_response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(GoodsReceipt.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), 1)

class PurchaseOrderRetrievalAPITests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="po-reader@example.com",
            password="TestPassword123!",
        )

        self.organization = Organization.objects.create(
            name="PO Reader Electronics",
            slug="po-reader-electronics",
        )

        self.membership = Membership.objects.create(
            organization=self.organization,
            user=self.user,
            role=Membership.Role.OWNER,
        )

        self.supplier = Supplier.objects.create(
            organization=self.organization,
            name="Samsung Distributor",
        )

        self.product = Product.objects.create(
            organization=self.organization,
            name="Samsung Laptop",
        )

        self.variant = ProductVariant.objects.create(
            organization=self.organization,
            product=self.product,
            name="Samsung Laptop 16GB",
            sku="SAMSUNG-LAPTOP-001",
            unit=ProductVariant.Unit.PIECE,
            cost_price=Decimal("50000.00"),
            selling_price=Decimal("60000.00"),
        )

        self.purchase_order = PurchaseOrder.objects.create(
            organization=self.organization,
            supplier=self.supplier,
            created_by=self.user,
            notes="Test purchase order",
        )

        self.order_item = PurchaseOrderItem.objects.create(
            purchase_order=self.purchase_order,
            variant=self.variant,
            quantity_ordered=Decimal("10.000"),
            unit_cost=Decimal("50000.00"),
        )

        self.purchase_order = submit_purchase_order(
            self.purchase_order.id
        )

        self.list_url = reverse(
            "purchase-order-list",
            kwargs={
                "organization_id": self.organization.id,
            },
        )

        self.detail_url = reverse(
            "purchase-order-detail",
            kwargs={
                "organization_id": self.organization.id,
                "pk": self.purchase_order.id,
            },
        )

        self.client.force_authenticate(user=self.user)

    def test_owner_can_list_purchase_orders(self):
        response = self.client.get(self.list_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(response.data["count"], 1)
        self.assertEqual(len(response.data["results"]), 1)

        self.assertEqual(
            response.data["results"][0]["id"],
            str(self.purchase_order.id),
        )

    def test_all_active_roles_can_list_purchase_orders(self):
        roles = [
            Membership.Role.OWNER,
            Membership.Role.MANAGER,
            Membership.Role.SALES,
            Membership.Role.INVENTORY,
        ]

        for role in roles:
            with self.subTest(role=role):
                self.membership.role = role
                self.membership.save(update_fields=["role"])

                response = self.client.get(self.list_url)

                self.assertEqual(
                    response.status_code,
                    status.HTTP_200_OK,
                )

    def test_all_active_roles_can_retrieve_purchase_order(self):
        roles = [
            Membership.Role.OWNER,
            Membership.Role.MANAGER,
            Membership.Role.SALES,
            Membership.Role.INVENTORY,
        ]

        for role in roles:
            with self.subTest(role=role):
                self.membership.role = role
                self.membership.save(update_fields=["role"])

                response = self.client.get(self.detail_url)

                self.assertEqual(
                    response.status_code,
                    status.HTTP_200_OK,
                )

    def test_unauthenticated_user_cannot_list_purchase_orders(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.list_url)

        self.assertIn(
            response.status_code,
            [
                status.HTTP_401_UNAUTHORIZED,
                status.HTTP_403_FORBIDDEN,
            ],
        )

    def test_inactive_membership_cannot_list_purchase_orders(self):
        self.membership.is_active = False
        self.membership.save(update_fields=["is_active"])

        response = self.client.get(self.list_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_foreign_organization_purchase_order_returns_404(self):
        other_user = User.objects.create_user(
            email="foreign-po-user@example.com",
            password="TestPassword123!",
        )

        other_organization = Organization.objects.create(
            name="Foreign Electronics",
            slug="foreign-electronics",
        )

        other_supplier = Supplier.objects.create(
            organization=other_organization,
            name="Foreign Supplier",
        )

        foreign_order = PurchaseOrder.objects.create(
            organization=other_organization,
            supplier=other_supplier,
            created_by=other_user,
        )

        response = self.client.get(
            reverse(
                "purchase-order-detail",
                kwargs={
                    "organization_id": self.organization.id,
                    "pk": foreign_order.id,
                },
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_list_does_not_include_foreign_organization_orders(self):
        other_user = User.objects.create_user(
            email="foreign-list-user@example.com",
            password="TestPassword123!",
        )

        other_organization = Organization.objects.create(
            name="Another Electronics",
            slug="another-electronics",
        )

        other_supplier = Supplier.objects.create(
            organization=other_organization,
            name="Another Supplier",
        )

        PurchaseOrder.objects.create(
            organization=other_organization,
            supplier=other_supplier,
            created_by=other_user,
        )

        response = self.client.get(self.list_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(response.data["count"], 1)

        returned_ids = {
            item["id"] for item in response.data["results"]
        }

        self.assertEqual(
            returned_ids,
            {str(self.purchase_order.id)},
        )

    def test_filter_by_status(self):
        response = self.client.get(
            self.list_url,
            {"status": PurchaseOrder.Status.ORDERED},
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(response.data["count"], 1)

        self.assertEqual(
            response.data["results"][0]["status"],
            PurchaseOrder.Status.ORDERED,
        )

    def test_invalid_status_filter_returns_400(self):
        response = self.client.get(
            self.list_url,
            {"status": "INVALID_STATUS"},
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_search_by_order_number(self):
        response = self.client.get(
            self.list_url,
            {"search": self.purchase_order.order_number},
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(response.data["count"], 1)

    def test_search_by_supplier_name(self):
        response = self.client.get(
            self.list_url,
            {"search": "Samsung"},
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(response.data["count"], 1)

    def test_search_with_no_match_returns_empty_results(self):
        response = self.client.get(
            self.list_url,
            {"search": "Nonexistent Supplier"},
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(response.data["count"], 0)
        self.assertEqual(response.data["results"], [])

    def test_pagination(self):
        for index in range(2):
            PurchaseOrder.objects.create(
                organization=self.organization,
                supplier=self.supplier,
                created_by=self.user,
                notes=f"Additional order {index}",
            )

        response = self.client.get(
            self.list_url,
            {"page": 1, "page_size": 2},
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(response.data["count"], 3)
        self.assertEqual(len(response.data["results"]), 2)
        self.assertIsNotNone(response.data["next"])

    def test_page_size_cannot_exceed_maximum(self):
        response = self.client.get(
            self.list_url,
            {"page_size": 500},
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        # The maximum configured page size is 100.
        self.assertLessEqual(
            len(response.data["results"]),
            100,
        )

    def test_detail_contains_purchase_order_items_and_totals(self):
        response = self.client.get(self.detail_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        data = response.data

        self.assertEqual(
            data["id"],
            str(self.purchase_order.id),
        )

        self.assertEqual(
            data["supplier"]["name"],
            "Samsung Distributor",
        )

        self.assertEqual(
            data["created_by_email"],
            self.user.email,
        )

        self.assertEqual(
            data["total_amount"],
            "500000.00",
        )

        self.assertEqual(len(data["items"]), 1)

        item = data["items"][0]

        self.assertEqual(
            item["product_name"],
            "Samsung Laptop",
        )

        self.assertEqual(
            item["variant_name"],
            "Samsung Laptop 16GB",
        )

        self.assertEqual(
            item["sku"],
            "SAMSUNG-LAPTOP-001",
        )

        self.assertEqual(
            item["quantity_ordered"],
            "10.000",
        )

        self.assertEqual(
            item["unit_cost"],
            "50000.00",
        )

        self.assertEqual(
            item["line_total"],
            "500000.00",
        )

    def test_detail_for_nonexistent_purchase_order_returns_404(self):
        import uuid

        response = self.client.get(
            reverse(
                "purchase-order-detail",
                kwargs={
                    "organization_id": self.organization.id,
                    "pk": uuid.uuid4(),
                },
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )


class PurchaseOrderCreationAPITests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="po-creator@example.com",
            password="TestPassword123!",
        )

        self.organization = Organization.objects.create(
            name="PO Creation Electronics",
            slug="po-creation-electronics",
        )

        self.membership = Membership.objects.create(
            organization=self.organization,
            user=self.user,
            role=Membership.Role.OWNER,
        )

        self.supplier = Supplier.objects.create(
            organization=self.organization,
            name="Creation Supplier",
        )

        self.product = Product.objects.create(
            organization=self.organization,
            name="Creation Laptop",
        )

        self.variant = ProductVariant.objects.create(
            organization=self.organization,
            product=self.product,
            name="Creation Laptop 16GB",
            sku="CREATE-LAPTOP-001",
            unit=ProductVariant.Unit.PIECE,
            cost_price=Decimal("50000.00"),
            selling_price=Decimal("60000.00"),
        )

        self.url = reverse(
            "purchase-order-list",
            kwargs={"organization_id": self.organization.id},
        )

        self.payload = {
            "supplier_id": str(self.supplier.id),
            "expected_delivery_date": "2026-12-10",
            "notes": "December electronics stock",
            "items": [
                {
                    "variant_id": str(self.variant.id),
                    "quantity_ordered": "10.000",
                    "unit_cost": "50000.00",
                }
            ],
        }

        self.client.force_authenticate(user=self.user)

    def test_owner_can_create_purchase_order(self):
        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertEqual(
            response.data["status"],
            PurchaseOrder.Status.DRAFT,
        )

        self.assertIsNone(response.data["order_number"])
        self.assertIsNone(response.data["ordered_at"])
        self.assertIsNone(response.data["submitted_at"])

        self.assertEqual(
            Decimal(str(response.data["total_amount"])),
            Decimal("500000.00"),
        )

        self.assertEqual(len(response.data["items"]), 1)

        self.assertEqual(
            PurchaseOrder.objects.filter(
                organization=self.organization
            ).count(),
            1,
        )

    def test_manager_can_create_purchase_order(self):
        self.membership.role = Membership.Role.MANAGER
        self.membership.save(update_fields=["role"])

        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

    def test_sales_and_inventory_cannot_create_purchase_order(self):
        for role in [
            Membership.Role.SALES,
            Membership.Role.INVENTORY,
        ]:
            with self.subTest(role=role):
                self.membership.role = role
                self.membership.save(update_fields=["role"])

                response = self.client.post(
                    self.url,
                    self.payload,
                    format="json",
                )

                self.assertEqual(
                    response.status_code,
                    status.HTTP_403_FORBIDDEN,
                )

    def test_unauthenticated_user_cannot_create_purchase_order(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertIn(
            response.status_code,
            [
                status.HTTP_401_UNAUTHORIZED,
                status.HTTP_403_FORBIDDEN,
            ],
        )

    def test_inactive_membership_cannot_create_purchase_order(self):
        self.membership.is_active = False
        self.membership.save(update_fields=["is_active"])

        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_foreign_organization_supplier_is_rejected(self):
        other_organization = Organization.objects.create(
            name="Other Electronics",
            slug="other-electronics",
        )

        other_supplier = Supplier.objects.create(
            organization=other_organization,
            name="Foreign Supplier",
        )

        payload = {
            **self.payload,
            "supplier_id": str(other_supplier.id),
        }

        response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(PurchaseOrder.objects.count(), 0)

    def test_foreign_organization_variant_is_rejected(self):
        other_organization = Organization.objects.create(
            name="Other Variant Electronics",
            slug="other-variant-electronics",
        )

        other_product = Product.objects.create(
            organization=other_organization,
            name="Foreign Laptop",
        )

        other_variant = ProductVariant.objects.create(
            organization=other_organization,
            product=other_product,
            name="Foreign Laptop Variant",
            sku="FOREIGN-LAPTOP-001",
            unit=ProductVariant.Unit.PIECE,
            cost_price=Decimal("40000.00"),
            selling_price=Decimal("50000.00"),
        )

        payload = {
            **self.payload,
            "items": [
                {
                    **self.payload["items"][0],
                    "variant_id": str(other_variant.id),
                }
            ],
        }

        response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(PurchaseOrder.objects.count(), 0)

    def test_duplicate_variants_are_rejected(self):
        payload = {
            **self.payload,
            "items": [
                self.payload["items"][0],
                self.payload["items"][0],
            ],
        }

        response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(PurchaseOrder.objects.count(), 0)

    def test_empty_items_are_rejected(self):
        payload = {
            **self.payload,
            "items": [],
        }

        response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(PurchaseOrder.objects.count(), 0)

    def test_invalid_quantity_is_rejected(self):
        for quantity in ["0.000", "-1.000"]:
            with self.subTest(quantity=quantity):
                payload = {
                    **self.payload,
                    "items": [
                        {
                            **self.payload["items"][0],
                            "quantity_ordered": quantity,
                        }
                    ],
                }

                response = self.client.post(
                    self.url,
                    payload,
                    format="json",
                )

                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )

        self.assertEqual(PurchaseOrder.objects.count(), 0)

    def test_negative_unit_cost_is_rejected(self):
        payload = {
            **self.payload,
            "items": [
                {
                    **self.payload["items"][0],
                    "unit_cost": "-1.00",
                }
            ],
        }

        response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(PurchaseOrder.objects.count(), 0)

    def test_zero_unit_cost_is_allowed(self):
        payload = {
            **self.payload,
            "items": [
                {
                    **self.payload["items"][0],
                    "unit_cost": "0.00",
                }
            ],
        }

        response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertEqual(
            Decimal(str(response.data["total_amount"])),
            Decimal("0.00"),
        )

    def test_multiple_items_are_created(self):
        second_variant = ProductVariant.objects.create(
            organization=self.organization,
            product=self.product,
            name="Creation Laptop 32GB",
            sku="CREATE-LAPTOP-002",
            unit=ProductVariant.Unit.PIECE,
            cost_price=Decimal("60000.00"),
            selling_price=Decimal("70000.00"),
        )

        payload = {
            **self.payload,
            "items": [
                self.payload["items"][0],
                {
                    "variant_id": str(second_variant.id),
                    "quantity_ordered": "2.000",
                    "unit_cost": "60000.00",
                },
            ],
        }

        response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertEqual(len(response.data["items"]), 2)

        self.assertEqual(
            Decimal(str(response.data["total_amount"])),
            Decimal("620000.00"),
        )

        self.assertEqual(PurchaseOrderItem.objects.count(), 2)

    def test_creating_draft_does_not_modify_inventory(self):
        balance_count_before = InventoryBalance.objects.count()
        movement_count_before = StockMovement.objects.count()

        response = self.client.post(
            self.url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertEqual(
            InventoryBalance.objects.count(),
            balance_count_before,
        )

        self.assertEqual(
            StockMovement.objects.count(),
            movement_count_before,
        )


class PurchaseOrderUpdateAPITests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="po-updater@example.com",
            password="TestPassword123!",
        )

        self.organization = Organization.objects.create(
            name="PO Update Electronics",
            slug="po-update-electronics",
        )

        self.membership = Membership.objects.create(
            organization=self.organization,
            user=self.user,
            role=Membership.Role.OWNER,
        )

        self.supplier = Supplier.objects.create(
            organization=self.organization,
            name="Original Update Supplier",
        )

        self.second_supplier = Supplier.objects.create(
            organization=self.organization,
            name="Replacement Update Supplier",
        )

        self.product = Product.objects.create(
            organization=self.organization,
            name="Update Laptop",
        )

        self.variant = ProductVariant.objects.create(
            organization=self.organization,
            product=self.product,
            name="Update Laptop 16GB",
            sku="UPDATE-LAPTOP-001",
            unit=ProductVariant.Unit.PIECE,
            cost_price=Decimal("50000.00"),
            selling_price=Decimal("60000.00"),
        )

        self.second_variant = ProductVariant.objects.create(
            organization=self.organization,
            product=self.product,
            name="Update Laptop 32GB",
            sku="UPDATE-LAPTOP-002",
            unit=ProductVariant.Unit.PIECE,
            cost_price=Decimal("60000.00"),
            selling_price=Decimal("70000.00"),
        )

        self.purchase_order = PurchaseOrder.objects.create(
            organization=self.organization,
            supplier=self.supplier,
            created_by=self.user,
            status=PurchaseOrder.Status.DRAFT,
            expected_delivery_date="2026-12-20",
            notes="Original notes",
        )

        self.purchase_order_item = PurchaseOrderItem.objects.create(
            purchase_order=self.purchase_order,
            variant=self.variant,
            quantity_ordered=Decimal("10.000"),
            unit_cost=Decimal("50000.00"),
        )

        self.url = reverse(
            "purchase-order-detail",
            kwargs={
                "organization_id": self.organization.id,
                "pk": self.purchase_order.id,
            },
        )

        self.payload = {
            "supplier_id": str(self.second_supplier.id),
            "expected_delivery_date": "2026-12-25",
            "notes": "Updated delivery notes",
        }

        self.client.force_authenticate(user=self.user)

    def test_owner_can_update_draft_purchase_order(self):
        response = self.client.patch(
            self.url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.supplier_id,
            self.second_supplier.id,
        )

        self.assertEqual(
            str(self.purchase_order.expected_delivery_date),
            "2026-12-25",
        )

        self.assertEqual(
            self.purchase_order.notes,
            "Updated delivery notes",
        )

        self.assertEqual(
            self.purchase_order.status,
            PurchaseOrder.Status.DRAFT,
        )

    def test_manager_can_update_draft_purchase_order(self):
        self.membership.role = Membership.Role.MANAGER
        self.membership.save(update_fields=["role"])

        response = self.client.patch(
            self.url,
            {"notes": "Manager updated notes"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.notes,
            "Manager updated notes",
        )

    def test_sales_role_cannot_update_purchase_order(self):
        self.membership.role = Membership.Role.SALES
        self.membership.save(update_fields=["role"])

        response = self.client.patch(
            self.url,
            {"notes": "Unauthorized update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.notes,
            "Original notes",
        )

    def test_inventory_role_cannot_update_purchase_order(self):
        self.membership.role = Membership.Role.INVENTORY
        self.membership.save(update_fields=["role"])

        response = self.client.patch(
            self.url,
            {"notes": "Unauthorized update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_empty_patch_is_rejected(self):
        response = self.client.patch(
            self.url,
            {},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_ordered_purchase_order_cannot_be_updated(self):
        self.purchase_order.status = PurchaseOrder.Status.ORDERED
        self.purchase_order.order_number = "PO-2026-000001"
        self.purchase_order.submitted_at = timezone.now()
        self.purchase_order.ordered_at = timezone.now()
        self.purchase_order.save()

        response = self.client.patch(
            self.url,
            {"notes": "Attempted update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.notes,
            "Original notes",
        )

    def test_omitting_items_preserves_existing_items(self):
        response = self.client.patch(
            self.url,
            {"notes": "Header only update"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.assertEqual(
            self.purchase_order.items.count(),
            1,
        )

        item = self.purchase_order.items.get()

        self.assertEqual(item.variant_id, self.variant.id)
        self.assertEqual(item.quantity_ordered, Decimal("10.000"))


    def test_supplied_items_replace_existing_items(self):
        response = self.client.patch(
            self.url,
            {
                "items": [
                    {
                        "variant_id": str(self.second_variant.id),
                        "quantity_ordered": "5.000",
                        "unit_cost": "60000.00",
                    }
                ]
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        items = list(self.purchase_order.items.all())

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].variant_id, self.second_variant.id)
        self.assertEqual(items[0].quantity_ordered, Decimal("5.000"))


    def test_empty_items_list_is_rejected(self):
        response = self.client.patch(
            self.url,
            {"items": []},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(self.purchase_order.items.count(), 1)


    def test_duplicate_variants_are_rejected(self):
        response = self.client.patch(
            self.url,
            {
                "items": [
                    {
                        "variant_id": str(self.variant.id),
                        "quantity_ordered": "5.000",
                        "unit_cost": "50000.00",
                    },
                    {
                        "variant_id": str(self.variant.id),
                        "quantity_ordered": "3.000",
                        "unit_cost": "50000.00",
                    },
                ]
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(self.purchase_order.items.count(), 1)


    def test_foreign_organization_supplier_is_rejected(self):
        foreign_organization = Organization.objects.create(
            name="Foreign Electronics",
            slug="foreign-electronics",
        )

        foreign_supplier = Supplier.objects.create(
            organization=foreign_organization,
            name="Foreign Supplier",
        )

        response = self.client.patch(
            self.url,
            {"supplier_id": str(foreign_supplier.id)},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.supplier_id,
            self.supplier.id,
        )


    def test_foreign_organization_purchase_order_returns_404(self):
        foreign_organization = Organization.objects.create(
            name="Another Electronics",
            slug="another-electronics",
        )

        foreign_supplier = Supplier.objects.create(
            organization=foreign_organization,
            name="Another Supplier",
        )

        foreign_order = PurchaseOrder.objects.create(
            organization=foreign_organization,
            supplier=foreign_supplier,
            created_by=self.user,
            status=PurchaseOrder.Status.DRAFT,
        )

        foreign_url = reverse(
            "purchase-order-detail",
            kwargs={
                "organization_id": self.organization.id,
                "pk": foreign_order.id,
            },
        )

        response = self.client.patch(
            foreign_url,
            {"notes": "Unauthorized tenant update"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )


    def test_invalid_item_rolls_back_header_changes(self):
        self.second_variant.is_active = False
        self.second_variant.save(update_fields=["is_active"])

        response = self.client.patch(
            self.url,
            {
                "supplier_id": str(self.second_supplier.id),
                "notes": "This update must roll back",
                "items": [
                    {
                        "variant_id": str(self.second_variant.id),
                        "quantity_ordered": "5.000",
                        "unit_cost": "60000.00",
                    }
                ],
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.supplier_id,
            self.supplier.id,
        )

        self.assertEqual(
            self.purchase_order.notes,
            "Original notes",
        )

        self.assertEqual(self.purchase_order.items.count(), 1)

        self.assertEqual(
            self.purchase_order.items.get().variant_id,
            self.variant.id,
        )


    def test_update_does_not_modify_inventory(self):
        balance_count_before = InventoryBalance.objects.filter(
            organization=self.organization,
        ).count()

        movement_count_before = StockMovement.objects.filter(
            organization=self.organization,
        ).count()

        response = self.client.patch(
            self.url,
            {
                "items": [
                    {
                        "variant_id": str(self.second_variant.id),
                        "quantity_ordered": "5.000",
                        "unit_cost": "60000.00",
                    }
                ]
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.assertEqual(
            InventoryBalance.objects.filter(
                organization=self.organization,
            ).count(),
            balance_count_before,
        )

        self.assertEqual(
            StockMovement.objects.filter(
                organization=self.organization,
            ).count(),
            movement_count_before,
        )


class PurchaseOrderCancellationAPITests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="po-canceller@example.com",
            password="TestPassword123!",
        )

        self.organization = Organization.objects.create(
            name="PO Cancellation Electronics",
            slug="po-cancellation-electronics",
        )

        self.membership = Membership.objects.create(
            organization=self.organization,
            user=self.user,
            role=Membership.Role.OWNER,
        )

        self.supplier = Supplier.objects.create(
            organization=self.organization,
            name="Cancellation Supplier",
        )

        self.product = Product.objects.create(
            organization=self.organization,
            name="Cancellation Laptop",
        )

        self.variant = ProductVariant.objects.create(
            organization=self.organization,
            product=self.product,
            name="Cancellation Laptop 16GB",
            sku="CANCEL-LAPTOP-001",
            unit=ProductVariant.Unit.PIECE,
            cost_price=Decimal("50000.00"),
            selling_price=Decimal("60000.00"),
        )

        self.purchase_order = PurchaseOrder.objects.create(
            organization=self.organization,
            supplier=self.supplier,
            created_by=self.user,
            status=PurchaseOrder.Status.DRAFT,
        )

        self.order_item = PurchaseOrderItem.objects.create(
            purchase_order=self.purchase_order,
            variant=self.variant,
            quantity_ordered=Decimal("10.000"),
            unit_cost=Decimal("50000.00"),
        )

        self.url = reverse(
            "purchase-order-cancel",
            kwargs={
                "organization_id": self.organization.id,
                "pk": self.purchase_order.id,
            },
        )

        self.payload = {
            "reason": "Supplier could not fulfill the order."
        }

        self.client.force_authenticate(user=self.user)

    def cancel(self, payload=None):
        return self.client.post(
            self.url,
            payload if payload is not None else self.payload,
            format="json",
        )

    def receive(self, quantity):
        # Submit the draft before receiving goods.
        if self.purchase_order.status == PurchaseOrder.Status.DRAFT:
            self.purchase_order = submit_purchase_order(
                self.purchase_order.id
            )

        return receive_purchase_order(
            purchase_order_id=self.purchase_order.id,
            received_by=self.user,
            items=[
                {
                    "purchase_order_item_id": str(
                        self.order_item.id
                    ),
                    "quantity_received": str(quantity),
                }
            ],
        )

    def test_owner_can_cancel_draft_purchase_order(self):
        response = self.cancel()

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.status,
            PurchaseOrder.Status.CANCELLED,
        )

    def test_manager_can_cancel_draft_purchase_order(self):
        self.membership.role = Membership.Role.MANAGER
        self.membership.save(update_fields=["role"])

        response = self.cancel()

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.status,
            PurchaseOrder.Status.CANCELLED,
        )

    def test_sales_member_cannot_cancel_purchase_order(self):
        self.membership.role = Membership.Role.SALES
        self.membership.save(update_fields=["role"])

        response = self.cancel()

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_inventory_member_cannot_cancel_purchase_order(self):
        self.membership.role = Membership.Role.INVENTORY
        self.membership.save(update_fields=["role"])

        response = self.cancel()

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_unauthenticated_user_cannot_cancel_purchase_order(self):
        self.client.force_authenticate(user=None)

        response = self.cancel()

        self.assertIn(
            response.status_code,
            [
                status.HTTP_401_UNAUTHORIZED,
                status.HTTP_403_FORBIDDEN,
            ],
        )

    def test_missing_reason_is_rejected(self):
        response = self.cancel({})

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.status,
            PurchaseOrder.Status.DRAFT,
        )

    def test_blank_reason_is_rejected(self):
        response = self.cancel({"reason": "   "})

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_cancellation_records_audit_information(self):
        response = self.cancel({
            "reason": "  Duplicate purchase order.  "
        })

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.cancelled_by,
            self.user,
        )

        self.assertIsNotNone(
            self.purchase_order.cancelled_at
        )

        self.assertEqual(
            self.purchase_order.cancellation_reason,
            "Duplicate purchase order.",
        )

    def test_cancellation_preserves_purchase_order_items(self):
        original_item_count = (
            PurchaseOrderItem.objects.filter(
                purchase_order=self.purchase_order
            ).count()
        )

        response = self.cancel()

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(
            PurchaseOrderItem.objects.filter(
                purchase_order=self.purchase_order
            ).count(),
            original_item_count,
        )

    def test_ordered_purchase_order_can_be_cancelled(self):
        self.purchase_order = submit_purchase_order(
            self.purchase_order.id
        )

        original_order_number = self.purchase_order.order_number
        original_submitted_at = self.purchase_order.submitted_at

        response = self.cancel()

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.status,
            PurchaseOrder.Status.CANCELLED,
        )

        self.assertEqual(
            self.purchase_order.order_number,
            original_order_number,
        )

        self.assertEqual(
            self.purchase_order.submitted_at,
            original_submitted_at,
        )

    def test_partially_received_purchase_order_can_be_cancelled_without_changing_inventory(self):
        receipt = self.receive("4.000")

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.status,
            PurchaseOrder.Status.PARTIALLY_RECEIVED,
        )

        balance_before = InventoryBalance.objects.get(
            organization=self.organization,
            variant=self.variant,
        )

        on_hand_before = balance_before.quantity_on_hand
        damaged_before = balance_before.quantity_damaged

        movement_count_before = StockMovement.objects.filter(
            organization=self.organization,
            variant=self.variant,
        ).count()

        receipt_count_before = GoodsReceipt.objects.filter(
            purchase_order=self.purchase_order
        ).count()

        receipt_item_count_before = GoodsReceiptItem.objects.filter(
            goods_receipt__purchase_order=self.purchase_order
        ).count()

        response = self.cancel()

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.status,
            PurchaseOrder.Status.CANCELLED,
        )

        balance_after = InventoryBalance.objects.get(
            organization=self.organization,
            variant=self.variant,
        )

        self.assertEqual(
            balance_after.quantity_on_hand,
            on_hand_before,
        )

        self.assertEqual(
            balance_after.quantity_damaged,
            damaged_before,
        )

        self.assertEqual(
            StockMovement.objects.filter(
                organization=self.organization,
                variant=self.variant,
            ).count(),
            movement_count_before,
        )

        self.assertEqual(
            GoodsReceipt.objects.filter(
                purchase_order=self.purchase_order
            ).count(),
            receipt_count_before,
        )

        self.assertEqual(
            GoodsReceiptItem.objects.filter(
                goods_receipt__purchase_order=self.purchase_order
            ).count(),
            receipt_item_count_before,
        )

        self.assertTrue(
            GoodsReceipt.objects.filter(id=receipt.id).exists()
        )

    def test_received_purchase_order_cannot_be_cancelled(self):
        self.receive("10.000")

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.status,
            PurchaseOrder.Status.RECEIVED,
        )

        response = self.cancel()

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.purchase_order.refresh_from_db()

        self.assertEqual(
            self.purchase_order.status,
            PurchaseOrder.Status.RECEIVED,
        )

    def test_already_cancelled_purchase_order_cannot_be_cancelled_again(self):
        first_response = self.cancel()

        self.assertEqual(
            first_response.status_code,
            status.HTTP_200_OK,
        )

        second_response = self.cancel()

        self.assertEqual(
            second_response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_foreign_organization_purchase_order_returns_404(self):
        other_organization = Organization.objects.create(
            name="Other Cancellation Electronics",
            slug="other-cancellation-electronics",
        )

        other_supplier = Supplier.objects.create(
            organization=other_organization,
            name="Other Supplier",
        )

        other_purchase_order = PurchaseOrder.objects.create(
            organization=other_organization,
            supplier=other_supplier,
            created_by=self.user,
        )

        foreign_url = reverse(
            "purchase-order-cancel",
            kwargs={
                "organization_id": self.organization.id,
                "pk": other_purchase_order.id,
            },
        )

        response = self.client.post(
            foreign_url,
            self.payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

        other_purchase_order.refresh_from_db()

        self.assertEqual(
            other_purchase_order.status,
            PurchaseOrder.Status.DRAFT,
        )
