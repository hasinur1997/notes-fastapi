"""Seeds the database.

  python -m scripts.seed                                    # create the admin from ADMIN_* in .env (idempotent)
  python -m scripts.seed --fake --email you@x.com           # add ~120 marked test notes (+ shared ones) for that account
  python -m scripts.seed --fake --email you@x.com --count 200
  python -m scripts.seed --clear-fake --email you@x.com     # remove exactly the marked test data
  python -m scripts.seed --sample-posts                     # add sample authors and public posts (replaces earlier samples)
  python -m scripts.seed --clear-sample-posts               # remove the sample posts and authors

Fake data is always marked, so --clear-fake and --clear-sample-posts never touch real data.
"""
import argparse

from pydantic import ValidationError

from app.config import settings
from app.core import db
from app.schemas.common import Email
from app.services.admin_seed import ensure_admin
from app.services.fake_seed import FAKE_COLLABORATOR, clear_fake_data, seed_fake_data
from app.services.sample_posts import clear_sample_posts, seed_sample_posts
from scripts._common import run

DEFAULT_FAKE_COUNT = 120
MAX_FAKE_COUNT = 2000
_ENV_NAMES = {"name": "ADMIN_NAME", "email": "ADMIN_EMAIL", "password": "ADMIN_PASSWORD"}


def read_options() -> argparse.Namespace:
    """Reads and validates the command-line options."""
    parser = argparse.ArgumentParser(description="Seed the database")
    parser.add_argument("--fake", action="store_true")
    parser.add_argument("--clear-fake", action="store_true")
    parser.add_argument("--sample-posts", action="store_true")
    parser.add_argument("--clear-sample-posts", action="store_true")
    parser.add_argument("--email")
    parser.add_argument("--count", type=int, default=DEFAULT_FAKE_COUNT)
    options = parser.parse_args()
    if (options.fake or options.clear_fake) and not options.email:
        parser.error("--fake and --clear-fake need --email <the account to use>")
    if not 1 <= options.count <= MAX_FAKE_COUNT:
        parser.error(f"--count must be between 1 and {MAX_FAKE_COUNT}")
    if options.email:
        from pydantic import TypeAdapter

        try:
            options.email = TypeAdapter(Email).validate_python(options.email)
        except ValidationError:
            parser.error("--email is not a valid email address")
    return options


async def main() -> int:
    """Runs the requested seed action."""
    options = read_options()
    try:
        async with db.SessionFactory() as session:
            if options.clear_sample_posts:
                result = await clear_sample_posts(session)
                print(f"Removed {result['posts']} sample posts and {result['users']} sample authors.")
            elif options.sample_posts:
                result = await seed_sample_posts(session)
                print(f"Added {result['posts']} sample posts by {result['authors']} sample authors.\n"
                      "Remove them with: python -m scripts.seed --clear-sample-posts")
            elif options.clear_fake:
                result = await clear_fake_data(session, email=options.email)
                extra = f" and the {FAKE_COLLABORATOR['email']} test account" if result["users"] else ""
                print(f"Removed {result['notes']} test notes{extra}.")
            elif options.fake:
                result = await seed_fake_data(session, email=options.email, count=options.count)
                print(f"Added {result['own']} test notes for {options.email} and {result['sharedWithUser']} notes shared "
                      f"with it by {FAKE_COLLABORATOR['email']}.\n"
                      f"Remove them with: python -m scripts.seed --clear-fake --email {options.email}")
            else:
                result = await ensure_admin(session, settings.ADMIN_NAME, settings.ADMIN_EMAIL, settings.ADMIN_PASSWORD)
                print(f"Admin created: {result['email']}" if result["status"] == "created"
                      else f"Admin already exists: {result['email']} (unchanged)")
            await session.commit()
    except ValidationError as err:
        lines = "\n".join(f"  - {_ENV_NAMES.get(str(e['loc'][0]), e['loc'][0])}: {e['msg']}" for e in err.errors())
        print(f"Invalid values:\n{lines}")
        return 1
    except Exception as err:
        print(f"Seed failed: {err}")
        return 1
    return 0


if __name__ == "__main__":
    run(main)
