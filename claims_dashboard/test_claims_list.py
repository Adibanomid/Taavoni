import re
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from ownership_claims.models import OwnershipClaim


class ClaimListCountingTests(TestCase):
    def test_counting_follows_sorted_filtered_pagination(self):
        self.client.force_login(get_user_model().objects.create_user(username="list-counter", is_staff=True))
        OwnershipClaim.objects.bulk_create([OwnershipClaim(file_number=920000 + i, status="unconfirmed") for i in range(52)])
        OwnershipClaim.objects.create(file_number=930001, status="incomplete")
        for page, expected in [(1, list(range(1, 51))), (2, [51, 52])]:
            for sort in ("file_number", "-file_number"):
                response = self.client.get(reverse("claims_dashboard:claims_page"), {"page": page, "page_size": 50, "sort": sort, "status": "unconfirmed"})
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                values = re.findall(r'<td data-row-number hidden>([^<]+)</td>', html)
                numbers = [int(value.translate(str.maketrans("\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9", "0123456789"))) for value in values]
                self.assertEqual(numbers, expected)
                self.assertContains(response, '<th data-row-number hidden scope="col">')
                self.assertContains(response, 'id="show-row-numbers"')
