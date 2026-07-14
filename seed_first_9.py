from contracts.models import Member, Contract, Payment

rows = [
    {
        "membership_number": 1,
        "first_name": "سید محمد",
        "last_name": "حسینی",
        "member_type": "main",
        "attorney_number": "97469",
        "attorney_date": "76/02/01",
        "payment_date": "76/11/5",
    },
    {
        "membership_number": 2,
        "first_name": "سعید",
        "last_name": "زین الدینی",
        "member_type": "ministry",
        "attorney_number": "97470",
        "attorney_date": "76/02/01",
        "payment_date": None,
    },
    {
        "membership_number": 3,
        "first_name": "محمدعلی",
        "last_name": "گلیج خانی",
        "member_type": "main",
        "attorney_number": "97471",
        "attorney_date": "76/02/01",
        "payment_date": None,
    },
    {
        "membership_number": 4,
        "first_name": "محمد",
        "last_name": "محمودی مقدم",
        "member_type": "main",
        "attorney_number": "97472",
        "attorney_date": "76/02/01",
        "payment_date": None,
    },
    {
        "membership_number": 5,
        "first_name": "محمد حسن",
        "last_name": "هادیان نائینی",
        "member_type": "ministry",
        "attorney_number": "97473",
        "attorney_date": "76/02/01",
        "payment_date": None,
    },
    {
        "membership_number": 6,
        "first_name": "مژگان",
        "last_name": "جمالی شادهی",
        "member_type": "main",
        "attorney_number": "97474",
        "attorney_date": "76/02/01",
        "payment_date": None,
    },
    {
        "membership_number": 7,
        "first_name": "هادی",
        "last_name": "خسروان",
        "member_type": "main",
        "attorney_number": "97475",
        "attorney_date": "76/02/01",
        "payment_date": None,
    },
    {
        "membership_number": 8,
        "first_name": "ابوالفضل",
        "last_name": "فردوسی",
        "member_type": "main",
        "attorney_number": "97476",
        "attorney_date": "76/02/01",
        "payment_date": None,
    },
    {
        "membership_number": 9,
        "first_name": "احمد",
        "last_name": "حکمت پور",
        "member_type": "ministry",
        "attorney_number": "97477",
        "attorney_date": "76/02/01",
        "payment_date": None,
    },
]

for row in rows:

    member, _ = Member.objects.get_or_create(
        membership_number=row["membership_number"],
        defaults={
            "first_name": row["first_name"],
            "last_name": row["last_name"],
            "member_type": row["member_type"],
        }
    )

    contract, _ = Contract.objects.get_or_create(
        member=member,
        defaults={
            "ownership_source": "power_of_attorney",
            "attorney_number": row["attorney_number"],
            "attorney_date": row["attorney_date"],
            "land_area": "450 متر",
            "has_ownership": True,
            "total_contract_price": 1140000,
        }
    )

    Payment.objects.get_or_create(
        contract=contract,
        amount=350000,
        defaults={
            "payment_date": row["payment_date"],
            "payment_target": "cooperative",
        }
    )

print("Done.")