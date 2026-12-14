from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import Membership, Organization

User = get_user_model()


class Command(BaseCommand):
    help = "Create the first organization and owner. All flags are required."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--password", required=True)
        parser.add_argument("--name", required=True)
        parser.add_argument("--org-name", required=True)
        parser.add_argument("--currency", required=True)

    def handle(self, *args, **options):
        email = options["email"].lower()
        if User.objects.filter(email=email).exists():
            raise CommandError(f"User {email} already exists")
        if Organization.objects.filter(name=options["org_name"]).exists():
            raise CommandError(f"Organization {options['org_name']} already exists")

        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=options["password"],
                name=options["name"],
                is_staff=True,
            )
            org = Organization.objects.create(
                name=options["org_name"],
                reporting_currency=options["currency"],
            )
            Membership.objects.create(user=user, organization=org, role=Membership.Role.OWNER)

        self.stdout.write(self.style.SUCCESS(f"Created owner {email} in {org.name}"))
