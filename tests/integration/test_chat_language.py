"""Verify language switching and exact parsing across the chat API."""

import httpx

from finance_api.main import create_app
from finance_core.clock import FixedClock
from finance_core.config import Settings
from tests.conftest import SwitchableLLM, new_conversation, register, say
from tests.integration.test_transfers import _account


async def test_gujarati_preference_preserves_profile_locale_and_exact_amount(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    profile = await client.patch("/api/v1/me/profile", json={"assistantLanguage": "gujarati"})
    assert profile.status_code == 200, profile.text
    assert profile.json()["profile"]["locale"] == "en-IN"
    assert (await client.get("/api/v1/me")).json()["profile"]["assistantLanguage"] == "gujarati"
    rejected = await client.patch("/api/v1/me/profile", json={"assistantLanguage": "gu-IN"})
    assert rejected.status_code == 422

    conversation = await new_conversation(client)
    result = await say(client, conversation, "ગઈકાલે ૨.૫ હજાર રૂપિયા ખર્ચ કર્યા on dinner")
    [tx] = result["assistantMessage"]["ui"][0]["transactions"]
    assert tx["amountMinor"] == 250000 and tx["currency"] == "INR"
    assert tx["occurredOn"] == "2026-10-23"
    assert "સાચવ્યા" in result["assistantMessage"]["content"]

    ambiguous = await say(client, conversation, "I spent સવા ૨ લાખ on dinner")
    assert "ચોક્કસ રકમ" in ambiguous["assistantMessage"]["content"]
    rows = (await client.get("/api/v1/transactions")).json()["items"]
    assert len(rows) == 1


async def test_hinglish_fallback_asks_before_saving_an_ambiguous_date(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    profile = await client.patch("/api/v1/me/profile", json={"assistantLanguage": "hinglish"})
    assert profile.status_code == 200
    conversation = await new_conversation(client)
    result = await say(client, conversation, "Kal dedh sau kharch kiya on dinner")
    question = result["pendingInteraction"]
    assert question["field"] == "date"
    assert "tareekh" in question["message"]
    assert (await client.get("/api/v1/transactions")).json()["items"] == []


async def test_gujarati_shared_expense_and_balance_keep_the_friend_and_exact_amount(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    assert (
        await client.patch("/api/v1/me/profile", json={"assistantLanguage": "gujarati"})
    ).status_code == 200
    conversation = await new_conversation(client)
    result = await say(client, conversation, "me and Jaymin spent 1000 on pizza, વહેંચો")
    question = result["pendingInteraction"]
    assert question["field"] == "friend"
    assert "Jaymin" in question["message"] and "મિત્ર" in question["message"]
    saved = await say(
        client,
        conversation,
        answer={"interactionId": question["id"], "action": "submit", "value": "add"},
    )
    message = saved["assistantMessage"]["content"]
    assert "વહેંચાયેલો ખર્ચ" in message and "Jaymin ₹500.00" in message
    balance = await say(client, conversation, "Jaymin પાસેથી મારે કેટલા રૂપિયા લેવાના છે?")
    assert "Jaymin પાસેથી તમારે ₹500.00 લેવાના છે" in balance["assistantMessage"]["content"]


async def test_each_clear_message_switches_language_without_changing_the_profile(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    await client.patch("/api/v1/me/profile", json={"assistantLanguage": "gujarati"})
    conversation = await new_conversation(client)
    gujarati = await say(client, conversation, "ગઈકાલે ₹350 dinner પર ખર્ચ કર્યા")
    assert "સાચવ્યા" in gujarati["assistantMessage"]["content"]
    hinglish = await say(client, conversation, "Aaj Swiggy pe dedh sau rupaye kharch kiya")
    assert "save ho gaya" in hinglish["assistantMessage"]["content"]
    assert hinglish["assistantMessage"]["ui"][0]["transactions"][0]["amountMinor"] == 15_000
    english = await say(client, conversation, "I spent ₹50 on dinner today")
    assert "Saved" in english["assistantMessage"]["content"]
    romanized = await say(client, conversation, "Aaje dinner no kharch batavo")
    assert "વ્યવહાર" in romanized["assistantMessage"]["content"]
    profile = (await client.get("/api/v1/me")).json()["profile"]
    assert (profile["assistantLanguage"], profile["locale"]) == ("gujarati", "en-IN")


async def test_neutral_amount_and_confirmation_keep_the_conversation_language_after_restart(
    client: httpx.AsyncClient, llm: SwitchableLLM, settings: Settings, clock: FixedClock
) -> None:
    await register(client)
    await _account(client, "HDFC")
    await _account(client, "Home Loan", kind="loan")
    conversation = await new_conversation(client)
    initial = await say(client, conversation, "HDFC થી Home Loan માં ચૂકવ્યા")
    assert initial["pendingInteraction"]["field"] == "amount"
    assert "રકમ" in initial["pendingInteraction"]["message"]
    second = create_app(settings, llm=llm, clock=clock)
    async with (
        second.router.lifespan_context(second),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=second),
            base_url="http://testserver",
            headers={"Origin": "http://localhost:3000"},
            cookies=client.cookies,
        ) as restarted,
    ):
        question = (await say(restarted, conversation, "350"))["pendingInteraction"]
        assert question["type"] == "confirmation"
        assert question["message"] == "લોન ખાતામાં કરેલી આ ચુકવણી નોંધીએ?"
        saved = await say(
            restarted, conversation, answer={"interactionId": question["id"], "action": "submit"}
        )
        assert "સાચવ્યા" in saved["assistantMessage"]["content"]
        assert saved["assistantMessage"]["ui"][0]["transactions"][0]["amountMinor"] == 35_000
        unrelated = await new_conversation(restarted)
        fresh = await say(restarted, unrelated, "350")
        assert (
            fresh["pendingInteraction"]["message"]
            == "Was ₹350.00 money you spent or money you received?"
        )
