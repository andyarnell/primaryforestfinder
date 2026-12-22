"""Audit / fix sharing on every owner-owned GEE asset the PFF GEE app reads.

The published app runs as a *different* user, so every custom asset it reads
(`projects/ee-andyarnellgee/...` or `users/andyarnellgee/...`) must be shared
publicly (`all_users_can_read`). An unshared asset shows up as an EMPTY layer /
failed export for app users while the owner sees it fine — e.g. the LAC
roads-vector export came back empty because the central/south-america road
assets weren't public, while Asia/AP (already public) worked.

This scans the app source (`pff_4.js` + `modules/*.js`), extracts every
owner-owned asset ID it references, expands the dynamic GRIP4 year template,
and audits their sharing. Default = READ-ONLY audit; add `--apply` to flip the
private ones to public (idempotent; preserves owners/writers).

    python tools/share_app_assets_public.py            # audit only
    python tools/share_app_assets_public.py --apply    # set the private ones public

Run from the repo root with the venv earthengine authenticated as the asset
owner (andyarnellgee):  `.venv/Scripts/earthengine authenticate`
"""
import glob
import json
import os
import re
import sys

import ee

EE_PROJECT = "ee-andyarnellgee"  # Cloud project for ee.Initialize()
SOURCES = ["pff_4.js"] + sorted(glob.glob("modules/*.js"))

# Owner-owned asset IDs. Stops at the first char outside the class, so a
# dynamically-built path (…/GRIP4_ExSet_ + year + …) is captured up to the
# template stub and expanded below.
ASSET_RE = re.compile(r"(?:projects/ee-andyarnellgee|users/andyarnellgee)/[A-Za-z0-9_./-]+")

# GRIP4 roads are loaded as `…/GRIP4_ExSet_<year>_AADTpred_20240312` with the
# year concatenated in code, so the regex only sees the `GRIP4_ExSet_` stub.
GRIP4_YEARS = (1990, 2000, 2015)
GRIP4_SUFFIX = "_AADTpred_20240312"


def collect_asset_ids():
    ids = set()
    for src in SOURCES:
        if not os.path.exists(src):
            continue
        with open(src, encoding="utf-8") as f:
            text = f.read()
        for m in ASSET_RE.findall(text):
            m = m.rstrip("/")
            if m.endswith("/apps"):
                continue  # `users/andyarnellgee/apps:modules/...` require root, not a data asset
            if m.endswith("GRIP4_ExSet_"):
                for yr in GRIP4_YEARS:
                    ids.add(m + str(yr) + GRIP4_SUFFIX)
                continue
            ids.add(m)
    return sorted(ids)


def is_public(acl):
    return bool(acl.get("all_users_can_read"))


def main():
    apply = "--apply" in sys.argv
    ee.Initialize(project=EE_PROJECT)

    ids = collect_asset_ids()
    print("Found %d owner-owned asset references in the app source.\n" % len(ids))

    public_n, private, missing = 0, [], []
    for aid in ids:
        try:
            acl = ee.data.getAssetAcl(aid)
        except Exception as e:  # noqa: BLE001 — non-existent / not-yours / API error
            missing.append((aid, str(e).splitlines()[0][:80]))
            print("  [MISSING ] %s" % aid)
            continue
        if is_public(acl):
            public_n += 1
            print("  [public  ] %s" % aid)
        else:
            private.append((aid, acl))
            print("  [PRIVATE ] %s" % aid)

    print("\n%d public, %d private, %d missing/error." % (public_n, len(private), len(missing)))
    if missing:
        print("Missing/error (likely commented-out / renamed / not yours - review):")
        for aid, msg in missing:
            print("   - %s  (%s)" % (aid, msg))

    if private and apply:
        print("\nApplying public read to %d asset(s)..." % len(private))
        changed, failed = 0, []
        for aid, acl in private:
            acl["all_users_can_read"] = True
            try:
                ee.data.setAssetAcl(aid, json.dumps(acl))
                changed += 1
                print("  [-> public] %s" % aid)
            except Exception as e:  # noqa: BLE001 — not the owner / API error
                failed.append((aid, str(e).splitlines()[0][:80]))
                print("  [skip — can't change] %s" % aid)
        print("\nSet %d public; %d could not be changed (likely not owner)." % (changed, len(failed)))
        for aid, msg in failed:
            print("   - %s  (%s)" % (aid, msg))
    elif private:
        print("\nDry run. Re-run with --apply to set the %d private asset(s) public." % len(private))
    else:
        print("All referenced assets already public — nothing to do.")


if __name__ == "__main__":
    main()
