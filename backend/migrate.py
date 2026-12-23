"""Standalone migration and fixture seeding entrypoint for production rollouts."""

from backend.main import initialize


def main():
    initialize()
    print("Migrations and synthetic fixtures applied.")


if __name__ == "__main__":
    main()
