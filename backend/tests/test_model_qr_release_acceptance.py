from asyncio import gather
from contextlib import AsyncExitStack
from functools import partial
from ipaddress import ip_address
from os import environ, name
from pathlib import Path
from socket import SOCK_STREAM, getaddrinfo
from ssl import create_default_context
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.config import PUBLICATION_LOCALES
from app.modules.catalog.model_qr_publication import (
    MODEL_QR_PUBLISH, MODEL_QR_WITHDRAW, publish_model_qr, withdraw_model_qr,
)
from app.modules.catalog.publication_store import ModelQrReleaseRoute, current_release
from app.modules.catalog.scan_translation import unit_options
from app.modules.translation.engine import register_translation_source, store_units
from app.worker import run_one
from test_batch_attachments import attachment, upload_file
from test_batch_links import brand_row, verify_existing_domain
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS, brand_client
from test_brand_scan_templates import create_code, version
from test_catalog_entries import create
from test_file_library import config, pdf_bytes
from test_product_content import response_data
from test_scan_translations import translation_patch
from test_staff_authentication import database_dsn, run


TLS_ENV = (
    "PBDMPS_TEST_PUBLIC_ROOT", "PBDMPS_TEST_PUBLIC_HTTPS_PORT",
    "PBDMPS_TEST_PUBLIC_CA", "PBDMPS_TEST_PUBLIC_ORIGIN",
)


def private_addresses(host, port):
    addresses = {ip_address(item[4][0]) for item in getaddrinfo(host, port, type=SOCK_STREAM)}
    assert addresses and all(address.is_private and not address.is_unspecified for address in addresses)
    return addresses


async def prepare_review(client, database_dsn, path, code, label, voltage, report):
    draft = await client.get(f"{path}/content")
    data = await response_data(draft)
    await response_data(await client.put(f"{path}/content", headers=version(draft), json={
        "basic_info": {**data["basic_info"], "rated_voltage": voltage},
        "content": data["content"], "locale": "en", "attachments": [report],
        "title_overrides": {"h1": f"Inspection {label}"},
    }))

    translations = f"{path}/translations"
    progress = await response_data(await client.get(translations))
    units = progress["source_units"]
    options = unit_options("en", units)
    async with await psycopg.AsyncConnection.connect(database_dsn) as connection:
        await register_translation_source(connection, "qr", code["id"], "en", units, **options)
        for locale in sorted(PUBLICATION_LOCALES - {"en"}):
            revised = {**units, "layout.h1": f"Inspection {label} {locale}"}
            await store_units(connection, "qr", code["id"], "en", units, locale, revised, "automatic", **options)
    progress = await response_data(await client.get(translations))
    await response_data(await client.patch(translations, json=translation_patch(
        progress, "fr", {"layout.h1": f"Rapport {label}"},
    )))

    current = await client.get(f"{path}/content")
    headers = version(current)
    review = await response_data(await client.post(f"{path}/reviews", headers=headers), 201)
    assert review["url"] == code["url"] and review["review_status"] == "pending"
    return headers, {"decision": "approve", "expected_review_id": review["review_id"]}


@pytest.mark.skipif(name != "posix" or not all(environ.get(key) for key in TLS_ENV), reason="需本机隔离的 Nginx HTTPS 发布环境")
def test_model_qr_formal_release_lifecycle_with_isolated_https(database_dsn, tmp_path):
    root = Path(environ["PBDMPS_TEST_PUBLIC_ROOT"])
    port = int(environ["PBDMPS_TEST_PUBLIC_HTTPS_PORT"])
    ca = Path(environ["PBDMPS_TEST_PUBLIC_CA"])
    origin = urlsplit(environ["PBDMPS_TEST_PUBLIC_ORIGIN"])
    addresses = private_addresses(origin.hostname, origin.port or 8080)
    settings = config(tmp_path, publication_review_required=True, publication_root=root,
                      publication_verify_port=port, publication_verify_ca_file=ca)

    def work(*, trust_certificate=True):
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            assert run_one(connection, {
                MODEL_QR_PUBLISH: partial(publish_model_qr, file_root=tmp_path, publication_root=root,
                                          verify_port=port, verify_ca_file=ca if trust_certificate else None),
                MODEL_QR_WITHDRAW: partial(withdraw_model_qr, publication_root=root),
            })

    def job_state(job_id):
        with psycopg.connect(database_dsn) as connection:
            return connection.execute(
                "SELECT state, last_error, result, payload FROM public.background_jobs WHERE id = %s", (job_id,),
            ).fetchone()

    async def check():
        async with brand_client(database_dsn, settings=settings, super_admin=True) as (owner, _), AsyncExitStack() as stack:
            reviewer = await other_admin(owner, owner._transport, stack, "phase08-reviewer")
            second_reviewer = await other_admin(owner, owner._transport, stack, "phase08-reviewer-two")
            https = await stack.enter_async_context(httpx.AsyncClient(
                verify=create_default_context(cafile=str(ca)), trust_env=False, timeout=5.0,
            ))

            async def prepare_code(brand_code, title):
                brand = (await brand_row(owner, brand_code))["id"]
                _, host = verify_existing_domain(database_dsn, brand)
                assert host != origin.hostname
                assert private_addresses(host, port) == addresses
                models = f"{BRANDS}/{brand}/models"
                model = await create(owner, models, brand_model=title)
                links = f"{models}/{model['id']}/qr-codes"
                code = await create_code(owner, links)
                address = urlsplit(code["url"])
                assert address.netloc == host and address.scheme == "https"
                route = ModelQrReleaseRoute(host, address.path, code["token"])
                assert route.page_path() == f"{address.path}?{address.query}"
                return brand, links, f"{links}/{code['id']}", code, route

            async def upload_report(brand, label, content):
                record = await upload_file(owner, database_dsn, tmp_path, brand, f"{label}.pdf", "application/pdf", content)
                return {**attachment(record, label), "role": "report"}

            async def fetch(route, path):
                assert path.startswith("/battery-info/")
                return await https.get(f"https://{route.host}:{port}{path}")

            async def assert_live_release(route, label, voltage, report, absent=None):
                release = current_release(root, route)
                assert release is not None
                for locale in (None, *sorted(PUBLICATION_LOCALES)):
                    response = await fetch(route, route.page_path(locale))
                    language = locale or "en"
                    heading = f"Rapport {label}" if language == "fr" else f"Inspection {label}"
                    if language not in {"en", "fr"}:
                        heading += f" {language}"
                    assert response.status_code == 200
                    assert response.headers["cache-control"] == "no-store"
                    assert f'<html lang="{language}"' in response.text
                    assert f"<h1>{heading}</h1>" in response.text and voltage in response.text
                    filename = f"{locale}.html" if locale else "index.html"
                    assert response.content == (release / filename).read_bytes()
                [asset] = list((release / "files").glob("*.pdf"))
                file_path = route.file_path(asset.name)
                response = await fetch(route, file_path)
                assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
                assert response.content == report == asset.read_bytes()
                if absent:
                    assert (await fetch(route, absent)).status_code == 404
                return file_path

            async def review_and_publish(path, code, label, voltage, report, *, concurrent=False):
                headers, decision = await prepare_review(owner, database_dsn, path, code, label, voltage, report)
                decision_path = f"{path}/reviews/decision"
                if concurrent:
                    rejected = await owner.post(decision_path, headers=headers, json=decision)
                    assert rejected.status_code == 403 and rejected.json()["code"] == "MODEL_QR_SELF_REVIEW"
                    responses = await gather(*(admin.post(decision_path, headers=headers, json=decision)
                                               for admin in (reviewer, second_reviewer)))
                    assert sorted(response.status_code for response in responses) == [200, 409]
                    denied = next(response for response in responses if response.status_code == 409)
                    assert denied.json()["code"] == "MODEL_QR_REVIEW_NOT_PENDING"
                else:
                    responses = [await reviewer.post(decision_path, headers=headers, json=decision)]
                accepted = await response_data(next(response for response in responses if response.status_code == 200))
                assert accepted["review_status"] == "approved" and accepted["status"] == "publishing"
                with psycopg.connect(database_dsn) as connection:
                    queued = connection.execute("""
                        SELECT id FROM public.background_jobs WHERE kind = %s AND payload->>'review_id' = %s
                    """, (MODEL_QR_PUBLISH, decision["expected_review_id"])).fetchall()
                assert len(queued) == 1
                return queued[0][0]

            brand, links, path, code, route = await prepare_code("charmast", "Phase 08 battery")
            other_brand, _, other_path, other_code, other_route = await prepare_code("veger", "Phase 08 other brand")
            first_pdf = pdf_bytes()
            next_pdf = first_pdf.replace(b"%PDF-1.4", b"%PDF-1.5", 1)
            other_pdf = first_pdf.replace(b"%PDF-1.4", b"%PDF-1.6", 1)
            assert len({first_pdf, next_pdf, other_pdf}) == 3
            first_report = await upload_report(brand, "Approval one", first_pdf)
            next_report = await upload_report(brand, "Approval two", next_pdf)
            next_report["slot_key"] = first_report["slot_key"]
            other_report = await upload_report(other_brand, "Other brand", other_pdf)

            first = await review_and_publish(path, code, "alpha", "7.31 V", first_report, concurrent=True)
            assert (await fetch(route, route.page_path())).status_code == 404
            work()
            first_asset = await assert_live_release(route, "alpha", "7.31 V", first_pdf)
            first_state, _, first_result, _ = job_state(first)
            assert first_state == "succeeded" and set(first_result["verification"]["languages"]) == PUBLICATION_LOCALES
            assert first_result["verification"]["file_count"] == 1

            await review_and_publish(other_path, other_code, "other", "6.28 V", other_report)
            work()
            other_asset = await assert_live_release(other_route, "other", "6.28 V", other_pdf)
            assert (await fetch(other_route, route.page_path())).status_code == 404
            assert (await fetch(other_route, first_asset)).status_code == 404

            failed = await review_and_publish(path, code, "beta", "9.42 V", next_report)
            work(trust_certificate=False)
            state, error, failure_result, approved_snapshot = job_state(failed)
            assert (state, error) == ("failed", "PUBLICATION_ONLINE_TLS")
            assert failure_result["verification"]["fallback"] == "previous"
            failed_code = next(item for item in (await response_data(await owner.get(links)))["items"] if item["id"] == code["id"])
            assert failed_code["review_status"] == "approved" and failed_code["status"] == "failed"
            assert failed_code["retry_publication_job_id"] == str(failed) and failed_code["url"] == code["url"]
            assert await assert_live_release(route, "alpha", "7.31 V", first_pdf) == first_asset

            retry_path = f"{path}/publication-jobs/{failed}/retry"
            attempts = await gather(*(admin.post(retry_path) for admin in (owner, reviewer)))
            retry, repeated = [await response_data(response, 202) for response in attempts]
            assert retry == repeated and retry["failed_job_id"] == str(failed)
            assert job_state(retry["job_id"])[3] == approved_snapshot
            work()
            assert await response_data(await owner.post(retry_path), 202) == retry
            second_asset = await assert_live_release(route, "beta", "9.42 V", next_pdf, absent=first_asset)
            assert second_asset != first_asset

            history = f"{path}/publication-history"
            versions = await response_data(await owner.get(history))
            assert versions["active_release_id"] == retry["job_id"]
            assert [item["id"] for item in versions["items"]] == [retry["job_id"], str(first)]
            body = {"reason": "恢复隔离环境已核验版本", "expected_release_id": retry["job_id"]}
            rollback = f"{history}/{first}/rollback"
            key = {"Idempotency-Key": uuid4().hex}
            restored = await response_data(await reviewer.post(rollback, headers=key, json=body), 202)
            assert await response_data(await reviewer.post(rollback, headers=key, json=body), 202) == restored
            work()
            assert await assert_live_release(route, "alpha", "7.31 V", first_pdf, absent=second_asset) == first_asset
            active = (await response_data(await owner.get(history)))["items"][0]
            assert active["id"] == restored["job_id"] and active["rollback_source_id"] == str(first)
            assert (await response_data(await owner.get(f"{path}/content")))["basic_info"]["rated_voltage"] == "9.42 V"

            headers = version(await owner.get(f"{path}/content"))
            assert (await owner.delete(path, headers=headers)).json()["code"] == "MODEL_QR_WITHDRAWAL_REVIEW_REQUIRED"
            removal = await response_data(await owner.post(
                f"{path}/withdrawal-reviews", headers=headers, json={"reason": "隔离环境受控撤下验收"},
            ), 201)
            assert removal["url"] == code["url"] and removal["withdrawal_review_status"] == "pending"
            withdrawal = {"decision": "approve", "expected_review_id": removal["withdrawal_review_id"]}
            assert (await owner.post(f"{path}/withdrawal-reviews/decision", headers=headers, json=withdrawal)).status_code == 403
            approved = await response_data(await reviewer.post(
                f"{path}/withdrawal-reviews/decision", headers=headers, json=withdrawal,
            ))
            assert approved["withdrawal_job_status"] == "queued"
            assert (await fetch(route, route.page_path())).status_code == 200
            work()
            assert current_release(root, route) is None
            for locale in (None, *sorted(PUBLICATION_LOCALES)):
                assert (await fetch(route, route.page_path(locale))).status_code == 404
            for asset in (first_asset, second_asset):
                assert (await fetch(route, asset)).status_code == 404
            assert await assert_live_release(other_route, "other", "6.28 V", other_pdf) == other_asset

            with psycopg.connect(database_dsn) as connection:
                original_url, deleted, published_id = connection.execute("""
                    SELECT url, deleted_at, published_release_id FROM public.model_qr_codes WHERE id = %s
                """, (code["id"],)).fetchone()
                assert original_url == code["url"] and deleted is not None and published_id is None
                events = {(action, actor, outcome): count for action, actor, outcome, count in connection.execute("""
                    SELECT action, actor_kind, outcome, count(*) FROM public.audit_events
                    WHERE object_kind = 'model_qr_codes' AND object_id = %s GROUP BY action, actor_kind, outcome
                """, (code["id"],))}
                assert events["model_qr_submit", "employee", "success"] == 2
                assert events["model_qr_approved", "employee", "success"] == 2
                assert events["model_qr_publish", "worker", "failure"] == 1
                assert events["model_qr_publish", "worker", "success"] == 2
                assert events["model_qr_publication_retry", "employee", "success"] == 1
                assert events["model_qr_rollback", "employee", "success"] == 1
                assert events["model_qr_rollback", "worker", "success"] == 1
                assert events["model_qr_withdraw_submit", "employee", "success"] == 1
                assert events["model_qr_withdraw_approved", "employee", "success"] == 1
                assert events["model_qr_withdraw", "worker", "success"] == 1

    run(check())
