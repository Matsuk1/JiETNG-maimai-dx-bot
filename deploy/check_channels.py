"""Validate resolved loopback routes without printing Compose environment values."""

import json
import re
import sys


def check(services):
    def origin(name):
        command = services[name]["command"]
        addresses = [arg for arg in command if re.fullmatch(r"127\.0\.0\.1:\d+", arg)]
        if len(addresses) != 1:
            raise ValueError(f"Cannot determine {name} listen address")
        return "http://" + addresses[0]

    core = origin("core")
    for name in ("line", "qq", "discord", "wechat"):
        if name in services and services[name]["environment"].get("CORE_URL", "").rstrip("/") != core:
            raise ValueError(f"{name} CORE_URL does not match core listener")
    if "line" in services:
        gateway = services["core"]["environment"].get("JIETNG_LINE_GATEWAY_URL", "")
        if gateway.rstrip("/") != origin("line"):
            raise ValueError("JIETNG_LINE_GATEWAY_URL does not match LINE listener")


if __name__ == "__main__":
    check(json.load(sys.stdin)["services"])
    print("Channel routes verified")
