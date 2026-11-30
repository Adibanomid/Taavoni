from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from ownership_claims.claim_numbers import split_claim_number
from ownership_claims.models import OwnershipClaim, Region
from .authoring_forms import ClaimCoreAuthoringForm
from .services import list_claims


class RegionTests(TestCase):
    def setUp(self):
        self.east = Region.objects.create(name="شرق")
        self.west = Region.objects.create(name="غرب")
        self.plain = OwnershipClaim.objects.create(file_number=123)
        self.regional = OwnershipClaim.objects.create(file_number=123, region=self.east)
        self.other = OwnershipClaim.objects.create(file_number=123, region=self.west)
        self.client.force_login(get_user_model().objects.create_user(username="region-staff", is_staff=True))

    def test_pair_uniqueness_including_missing_region_is_database_enforced(self):
        for region in [None, self.east]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                OwnershipClaim.objects.create(file_number=123, region=region)
        candidate = OwnershipClaim(file_number=123, region=self.east)
        with self.assertRaises(ValidationError):
            candidate.full_clean()

    def test_form_is_numeric_and_validates_number_region_together(self):
        data = {"file_number": "۱۲۳", "primary_evidence_type": "unknown", "status": "incomplete"}
        duplicate = ClaimCoreAuthoringForm(data=data)
        self.assertFalse(duplicate.is_valid())
        self.assertIn("file_number", duplicate.errors)
        self.regional.delete()
        distinct = ClaimCoreAuthoringForm(data={**data, "region": str(self.east.pk)})
        self.assertTrue(distinct.is_valid(), distinct.errors)
        self.assertEqual(distinct.cleaned_data["file_number"], 123)
        invalid = ClaimCoreAuthoringForm(data={**data, "file_number": "123-ب"})
        self.assertFalse(invalid.is_valid())
        edit = ClaimCoreAuthoringForm(data={**data, "region": self.west.pk}, instance=self.other)
        self.assertTrue(edit.is_valid(), edit.errors)

    def test_multiselect_region_filter_combines_with_existing_filters_and_chips(self):
        result = list_claims({"region": [str(self.east.pk), "none"]})
        self.assertEqual({row["id"] for row in result["results"]}, {self.plain.pk, self.regional.pk})
        response = self.client.get(reverse("claims_dashboard:claims_page"), {"region": [self.east.pk, "none"], "status": "incomplete"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-name="region"')
        self.assertContains(response, "منطقه: شرق")
        self.assertContains(response, "منطقه: بدون منطقه")
        self.assertEqual(response.context["pagination"]["total_items"], 2)

    def test_region_management_create_edit_and_protected_delete(self):
        response = self.client.get(reverse("claims_dashboard:regions_page"))
        self.assertEqual(response.status_code, 200)
        created = self.client.post(reverse("claims_dashboard:region_create_page"), {"name": "شمال"})
        region = Region.objects.get(name="شمال")
        self.assertRedirects(created, reverse("claims_dashboard:region_edit_page", args=[region.pk]))
        self.client.post(reverse("claims_dashboard:region_edit_page", args=[region.pk]), {"name": "جنوب"})
        region.refresh_from_db()
        self.assertEqual(region.name, "جنوب")
        self.client.post(reverse("claims_dashboard:region_delete_page", args=[self.east.pk]))
        self.assertTrue(Region.objects.filter(pk=self.east.pk).exists())
        self.client.post(reverse("claims_dashboard:region_delete_page", args=[region.pk]))
        self.assertFalse(Region.objects.filter(pk=region.pk).exists())

    def test_legacy_numeric_and_suffix_parsing(self):
        for original, expected in [("۱۲۳-ب", (123, "ب")), ("919/ب", (919, "ب")), ("00012", (12, "")), ("42ج", (42, "ج"))]:
            self.assertEqual(split_claim_number(original), expected)
        with self.assertRaises(ValueError):
            split_claim_number("unknown")
