"""Route liability operations through the chat workflow's shared clarification."""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import Command

from finance_core.ids import derived_id
from finance_core.interactions import ClarificationInteraction, Interaction
from finance_core.llm.schemas import ExtractedTransaction, LiabilitySpec, TurnUnderstanding
from finance_core.workflows.chat_language import chat_copy, chat_error
from finance_core.workflows.drafts import draft_from_extraction
from finance_core.workflows.liability_reads import answer_liability_read, read_liabilities
from finance_core.workflows.liability_writes import (
    LiabilityDraft,
    LiabilityWrites,
    apply_liability_answer,
)
from finance_core.workflows.state import AgentDeps, FinanceState, TurnContext, status_event


def liability_reply(
    text: str, ui: list[Interaction] | None = None, *, outcome: str = "liability_reply"
) -> FinanceState:
    return {
        "liability_reply": {
            "text": text,
            "ui": [item.model_dump(mode="json", by_alias=True) for item in ui or []],
        },
        "outcome": outcome,
        "liability_read": None,
        "liability_draft": None,
        "pending": None,
    }


def start_new_request(payload: dict[str, Any], message_id: str | None) -> Command[str]:
    """Give unrelated text to the ordinary router without reusing an old draft."""
    return Command(
        goto="understand",
        update={
            "user_text": str(payload.get("text", "")),
            "message_id": payload.get("messageId") or message_id,
            "followup": None,
            "pending": None,
        },
    )


def route_liability(
    understanding: TurnUnderstanding,
    update: dict[str, Any],
    ctx: TurnContext,
    *,
    text: str,
    message_id: str,
) -> Command[str] | None:
    intent = understanding.intent
    spec = understanding.liability or LiabilitySpec()
    if intent in ("account_balance", "account_position", "next_due"):
        return Command(
            goto="liability_read",
            update={
                **update,
                "liability_read": {
                    "kind": intent,
                    "account": spec.account,
                    "account_kind": spec.account_kind,
                    "currency": spec.currency,
                },
            },
        )
    if intent in ("record_card_bill", "update_card_bill", "record_debt_plan"):
        proposal = LiabilityDraft.from_spec(
            intent,
            spec,
            origin_message_id=message_id,
        )
        return Command(
            goto="liability_prepare",
            update={
                **update,
                "liability_draft": proposal.model_dump(mode="json"),
            },
        )
    if intent != "liability_transfer":
        return None
    if spec.transfer_kind is None:
        return Command(goto="respond", update={**update, "outcome": "nothing_to_record"})
    source, target = spec.asset_account, spec.account
    if spec.transfer_kind == "borrowing":
        source, target = target, source
    transfer = draft_from_extraction(
        ExtractedTransaction(
            type="transfer",
            amount=spec.amount,
            currency=spec.currency,
            account=source,
            to_account=target,
            date=spec.transfer_date,
            date_text=spec.transfer_date_text,
        ),
        draft_id=str(derived_id(message_id, 0)),
        origin_message_id=message_id,
        source_text=text,
        today=ctx.today,
        locale=ctx.locale,
    ).model_copy(update={"liability_kind": spec.transfer_kind})
    return Command(
        goto="prepare_record",
        update={
            **update,
            "drafts": [transfer.model_dump(mode="json")],
        },
    )


class LiabilityNodes:
    """Read scoped obligations and commit their reviewed changes."""

    def __init__(self, deps: AgentDeps) -> None:
        self._deps = deps

    async def read(self, state: FinanceState, runtime: Runtime[TurnContext]) -> Command[str]:
        ctx = runtime.context
        request = state.get("liability_read") or {}
        rounds = state.get("rounds") or 0
        async with self._deps.session_factory() as session:
            result = await read_liabilities(
                session,
                ctx.user,
                self._deps.clock,
                kind=request["kind"],
                interaction_id=f"liability-{state['message_id']}-{rounds}",
                account=request.get("account"),
                account_id=request.get("account_id"),
                account_kind=request.get("account_kind"),
                currency=request.get("currency"),
                notice=state.get("notice"),
            )
        if isinstance(result.interaction, ClarificationInteraction):
            if rounds >= self._deps.settings.agent_max_clarification_rounds:
                return Command(
                    goto="respond",
                    update=liability_reply(
                        chat_error(
                            ctx.assistant_language, "gave_up", "Please try an exact account name."
                        )
                    ),
                )
            return Command(
                goto="clarify",
                update={
                    "pending": result.interaction.model_dump(mode="json", by_alias=True),
                    "notice": None,
                },
            )
        return Command(goto="respond", update=liability_reply(result.message, [result.interaction]))

    async def prepare(self, state: FinanceState, runtime: Runtime[TurnContext]) -> Command[str]:
        ctx = runtime.context
        draft = LiabilityDraft.model_validate(state["liability_draft"])
        rounds = state.get("rounds") or 0
        async with self._deps.session_factory() as session:
            result = await LiabilityWrites(session, self._deps.clock).prepare(
                ctx, draft, rounds=rounds
            )
        if result.pending is None:
            assert result.text is not None
            return Command(goto="respond", update=liability_reply(result.text))
        # A complete statement can require six fields before the confirmation.
        if rounds > self._deps.settings.agent_max_clarification_rounds + 2:
            return Command(
                goto="respond",
                update=liability_reply(
                    chat_error(
                        ctx.assistant_language,
                        "gave_up",
                        "Please try again with more bill or loan details.",
                    )
                ),
            )
        return Command(
            goto="clarify",
            update={
                "liability_draft": result.draft.model_dump(mode="json"),
                "pending": result.pending.model_dump(mode="json", by_alias=True),
            },
        )

    def resume(
        self,
        state: FinanceState,
        ctx: TurnContext,
        pending: dict[str, Any],
        payload: dict[str, Any],
    ) -> Command[str]:
        processed = {
            "last_message_id": payload.get("messageId") or state.get("last_message_id"),
            "rounds": (state.get("rounds") or 0) + 1,
            "pending": None,
        }
        if request := state.get("liability_read"):
            answer = answer_liability_read(ctx.user, pending, payload)
            if answer.kind == "new_request":
                return start_new_request(payload, state.get("message_id"))
            if answer.kind == "cancelled":
                assert answer.message
                return Command(
                    goto="respond", update={**processed, **liability_reply(answer.message)}
                )
            return Command(
                goto="liability_read",
                update={
                    **processed,
                    "liability_read": {**request, "account_id": answer.account_id},
                    "notice": answer.message,
                },
            )
        draft = LiabilityDraft.model_validate(state["liability_draft"])
        response = apply_liability_answer(ctx, draft, pending, payload)
        if response.kind == "not_an_answer":
            return start_new_request(payload, state.get("message_id"))
        if response.kind == "cancel_all":
            return Command(
                goto="respond",
                update={
                    **processed,
                    **liability_reply(
                        chat_error(ctx.assistant_language, "cancelled", "Cancelled.")
                    ),
                },
            )
        return Command(
            goto="liability_save" if response.kind == "confirmed" else "liability_prepare",
            update={**processed, "liability_draft": response.draft.model_dump(mode="json")},
        )

    async def save(self, state: FinanceState, runtime: Runtime[TurnContext]) -> FinanceState:
        ctx = runtime.context
        runtime.stream_writer(status_event("saving", chat_copy(ctx.assistant_language, "saving")))
        draft = LiabilityDraft.model_validate(state["liability_draft"])
        async with self._deps.session_factory() as session:
            result = await LiabilityWrites(session, self._deps.clock).save(ctx, draft)
        if result.saved and self._deps.generation is not None:
            await self._deps.generation.bump(ctx.user_id)
        return liability_reply(
            result.text, result.ui, outcome="liability_saved" if result.saved else "liability_reply"
        )
