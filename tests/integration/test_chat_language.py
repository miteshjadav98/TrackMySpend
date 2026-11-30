"""Verify language preferences and exact parsing across the chat API."""

import httpx

from tests.conftest import new_conversation, register, say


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
    result = await say(client, conversation, "me and Jaymin spent 1000 on pizza, split it")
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
