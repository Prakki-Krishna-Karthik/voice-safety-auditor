"""Issue a local HMAC service token; keep the secret outside shell history in production."""
from __future__ import annotations

import argparse
import getpass
import sys

sys.path.insert(0, "src")
from voiceguard_api.auth import issue_token


parser = argparse.ArgumentParser()
parser.add_argument("tenant")
parser.add_argument("--roles", default="producer")
parser.add_argument("--ttl", type=int, default=3600)
args = parser.parse_args()
secret = getpass.getpass("VOICEGUARD_AUTH_SECRET: ")
print(issue_token(args.tenant, set(args.roles.split(",")), secret, args.ttl))
