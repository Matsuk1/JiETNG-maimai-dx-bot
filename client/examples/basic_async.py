"""Read the current player's profile with an existing OAuth access token."""
import asyncio
import os

from jietng import AsyncOAuthClient


async def main():
    client = AsyncOAuthClient(
        "https://endpoint.jietng.org", os.environ["JIETNG_CLIENT_ID"], os.environ["JIETNG_REDIRECT_URI"]
    )
    profile = await client.request(os.environ["JIETNG_ACCESS_TOKEN"])
    print("Profile fields", sorted(profile))


if __name__ == "__main__":
    asyncio.run(main())
