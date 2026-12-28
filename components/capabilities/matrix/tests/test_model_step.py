"""One model call as a component: what a model step requires, provides and refuses."""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from typing import Any

import pytest
from gnx.errors import ConfigError, NotFoundError
from pydantic import BaseModel

import matrix
from matrix import (
    MODEL_CALL,
    MODEL_STEP,
    PROMPT,
    CompilationError,
    Event,
    Inputs,
    MatrixConfig,
    ModelCall,
    ModelRequest,
    ModelRuntimeError,
    ModelStep,
    ModelStepConfig,
    RecordingObserver,
    RunContext,
    RunError,
    call_model,
    compose,
    default_registry,
)
from matrix.adapters._out.runtime.mock import MockModelRuntime, MockModelRuntimeConfig

CLAIMS = "acme.v1.claims"
RATING = "acme.v1.rating"


class Rating(BaseModel):
    score: int


def container(reply: str = '{"score": 4}', *, schema: bool = False, **more: Any) -> Any:
    registry = default_registry(discover=False)
    if schema:
        registry.register("payload-type", RATING, Rating)
    return compose(
        MatrixConfig.model_validate(
            {"model_runtimes": {"m": {"type": "mock", "default": reply}}, **more}
        ),
        registry=registry,
    )


def _step(config: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"name": "rate", "type": MODEL_STEP, "config": {"runtime": "m", **config}}]


async def test_a_model_step_renders_its_prompt_and_records_the_call() -> None:
    box = container()
    wiring = box.wire(
        _step({"inputs": {"claims": CLAIMS}, "prompt": "Rate:\n{claims}", "system": "Be fair."}),
        inputs=[CLAIMS],
    )
    assert wiring.components["rate"].requires == {CLAIMS}
    assert wiring.components["rate"].provides == {MODEL_CALL}
    run = await box.executor().run(wiring, {CLAIMS: "b is added"})
    (call,) = run.rows(MODEL_CALL)
    assert isinstance(call, ModelCall)
    assert (call.prompt, call.text, call.family) == ("Rate:\nb is added", '{"score": 4}', "mock")
    assert box.model_runtime("m").calls == [(None, "Rate:\nb is added")]


async def test_an_output_with_a_registered_schema_is_asked_for_as_that_structure() -> None:
    box = container(schema=True)
    wiring = box.wire(_step({"model": "judge", "output": RATING}), inputs=[PROMPT])
    run = await box.executor().run(wiring, {PROMPT: "rate it"})
    assert run.rows(RATING) == (Rating(score=4),)
    assert run.rows(MODEL_CALL)[0].value == {"score": 4}


async def test_an_output_without_a_schema_is_read_as_one_json_document() -> None:
    box = container(reply='Here:\n```json\n{"score": 2}\n```')
    wiring = box.wire(_step({"output": RATING}), inputs=[PROMPT])
    run = await box.executor().run(wiring, {PROMPT: "rate it"})
    assert run.rows(RATING) == ({"score": 2},)


async def test_a_reply_without_json_breaks_the_declared_output() -> None:
    box = container(reply="a four, I'd say")
    wiring = box.wire(_step({"output": RATING}), inputs=[PROMPT])
    with pytest.raises(RunError) as e:
        await box.executor().run(wiring, {PROMPT: "rate it"})
    assert (e.value.kind, e.value.cause_kind) == ("run_failed", "contract")
    assert "a four" in str(e.value) and "register a schema" in (e.value.fix or "")


class _Named:
    """A model runtime that resolves the name ``q`` alone and gives no output structure."""

    def check(self, model: str | None, *, uses: frozenset[str] = frozenset()) -> None:
        if model != "q":
            raise ConfigError(f"cannot resolve the model {model!r}", fix="name one of: q")
        if "output" in uses:
            raise ConfigError(f"model {model!r} gives no output structure", fix="drop output")

    async def call(self, request: ModelRequest) -> ModelCall:
        raise AssertionError("never called")


def test_a_model_or_a_structure_the_runtime_refuses_is_refused_when_the_step_is_built() -> None:
    """Regression: with the model runtime, an unknown model name got through
    compose, `matrix check` and `matrix plan`, then failed at run time as ``component``
    (exit 8). The step checks it with its runtime when it is built: ``config`` (exit 3); and
    with an ``output`` schema, that the runtime can give that structure on the model."""
    registry = default_registry(discover=False)
    registry.register("model-runtime", "acme.v1.model-runtime.named", _Named)
    registry.register("payload-type", RATING, Rating)
    box = compose(
        MatrixConfig.model_validate(
            {"model_runtimes": {"fast": {"type": "acme.v1.model-runtime.named"}}}
        ),
        registry=registry,
    )
    for config, said in [
        ({"model": "no-such"}, "no-such"),
        ({"model": "q", "output": RATING}, "structure"),
    ]:
        step = [{"name": "rate", "type": MODEL_STEP, "config": {"runtime": "fast", **config}}]
        with pytest.raises(CompilationError) as e:
            box.wire(step, inputs=[PROMPT])
        (found,) = e.value.problems
        assert found.path == "components.rate.config" and said in found.message
        assert matrix.exit_code(e.value) == 3
    ok = [{"name": "rate", "type": MODEL_STEP, "config": {"runtime": "fast", "model": "q"}}]
    box.wire(ok, inputs=[PROMPT])


@pytest.mark.parametrize(
    ("prompt", "said"),
    [("Rate:\n{claim}", "'claim'"), ("Rate them", "'claims'"), ("Rate {}", "positional")],
)
def test_a_prompt_template_is_checked_against_its_inputs_when_the_step_is_built(
    prompt: str, said: str
) -> None:
    with pytest.raises(ConfigError, match=said):
        ModelStep(
            ModelStepConfig(runtime="m", inputs={"claims": CLAIMS}, prompt=prompt),
            model_runtimes={"m": MockModelRuntime()},
        )


def test_an_unknown_model_runtime_names_the_composed_ones() -> None:
    with pytest.raises(NotFoundError, match="Composed: m"):
        ModelStep(ModelStepConfig(runtime="ghost"), model_runtimes={"m": MockModelRuntime()})


async def test_a_step_that_names_no_runtime_runs_on_the_only_one_composed() -> None:
    """Ruling M-RT: unset, ``runtime`` is the one model runtime the config composes, resolved
    when the step is built; its session row names that runtime as a named one's would."""
    box = container(reply="ok")
    wiring = box.wire([{"name": "ask", "type": MODEL_STEP, "config": {}}], inputs=[PROMPT])
    run = await box.executor().run(wiring, {PROMPT: "hello"})
    (session,) = run.rows("matrix.v1.session")
    assert (run.rows(MODEL_CALL)[0].text, session.runtime) == ("ok", "matrix.v1.model-runtime.mock")


@pytest.mark.parametrize(("names", "said"), [((), "none is composed"), (("a", "b"), "2 are")])
def test_a_step_that_names_no_runtime_is_refused_unless_exactly_one_is_composed(
    names: tuple[str, ...], said: str
) -> None:
    """With none composed, or several, a step that names none is a config problem at its
    ``runtime``, listing the ones there are: adding a second runtime never changes which one
    answers."""
    box = compose(
        MatrixConfig.model_validate({"model_runtimes": {n: {"type": "mock"} for n in names}}),
        registry=default_registry(discover=False),
    )
    with pytest.raises(CompilationError) as raised:
        box.wire([{"name": "ask", "type": MODEL_STEP, "config": {}}], inputs=[PROMPT])
    (found,) = raised.value.problems
    assert (found.path, found.kind, found.allowed) == (
        "components.ask.config.runtime", "missing_key", names,
    )  # fmt: skip
    assert said in found.message
    # A runtime named explicitly is held to the composed ones, as it always was.
    with pytest.raises(NotFoundError, match="no model runtime named 'm'"):
        ModelStep(ModelStepConfig(runtime="m"), model_runtimes={})


def test_several_inputs_need_a_prompt_template() -> None:
    with pytest.raises(ConfigError, match="no prompt template"):
        ModelStep(
            ModelStepConfig(runtime="m", inputs={"a": CLAIMS, "b": RATING}),
            model_runtimes={"m": MockModelRuntime()},
        )


async def test_a_single_input_is_the_prompt_as_it_stands() -> None:
    mock = MockModelRuntime(MockModelRuntimeConfig(responses={"hello": "hi"}))
    step = ModelStep(ModelStepConfig(runtime="m"), model_runtimes={"m": mock})
    out = await step.run(Inputs({PROMPT: ("hello",)}), RunContext("r", "s"))
    assert out[MODEL_CALL].text == "hi" and step.requires == {PROMPT}


def test_an_agent_bound_to_a_model_runtime_is_refused_with_the_step_that_fits() -> None:
    """A model call has no loop and no tools: an agent cannot run on one."""
    with pytest.raises(ConfigError) as e:
        container(agents={"a": {"runtime": "m", "system_prompt": "x"}})
    (found,) = e.value.problems
    assert found.path == "matrix.agents.a.runtime" and "a model runtime" in found.message
    assert "model-step" in (found.fix or "")


def test_two_model_steps_each_name_the_kind_of_their_reply() -> None:
    box = container()
    step = {"type": MODEL_STEP, "config": {"runtime": "m"}}
    with pytest.raises(CompilationError, match="a kind has one provider") as e:
        box.wire([{"name": "one", **step}, {"name": "two", **step}], inputs=[PROMPT])
    (clash,) = e.value.problems
    assert (clash.path, clash.got) == ("components.two.config.response", MODEL_CALL)


def test_the_mock_model_runtime_is_a_stand_in() -> None:
    """Changed requirement (owner ruling 2026-10-22): effects are removed. A stand-in is declared,
    never read from a runtime's effects. (That the hardline runtime is not one is
    ``test_hardline_model_runtime.py``'s.)"""
    box = container()
    box.wire(_step({}), inputs=[PROMPT])
    assert matrix.stands_in(box.registry.entry("model-runtime", "matrix.v1.model-runtime.mock"))


def test_a_model_step_s_fingerprint_follows_its_runtime_s_config() -> None:
    one = container(reply="a").wire(_step({}), inputs=[PROMPT]).fingerprints["rate"]
    two = container(reply="b").wire(_step({}), inputs=[PROMPT]).fingerprints["rate"]
    assert one != two
    assert one == container(reply="a").wire(_step({}), inputs=[PROMPT]).fingerprints["rate"]


def test_a_model_step_closes_its_runtime_s_connections_in_the_loop_that_made_them() -> None:
    """Regression: hardline keeps a model client per event loop and can close it only in
    that loop, while it runs, and nothing in matrix closed it, so each run left its clients
    open. A model step whose runtime holds connections (``SupportsAclose``) closes them when
    the run that made the calls ends, in that run's loop, once per run."""
    from matrix import Executor, wire

    class Closing(MockModelRuntime):
        def __init__(self) -> None:
            super().__init__(MockModelRuntimeConfig(default="ok"))
            self.closed_in: list[asyncio.AbstractEventLoop] = []
            self.called_in: list[asyncio.AbstractEventLoop] = []

        async def call(self, request: ModelRequest) -> ModelCall:
            self.called_in.append(asyncio.get_running_loop())
            return await super().call(request)

        async def aclose(self) -> None:
            self.closed_in.append(asyncio.get_running_loop())

    runtime = Closing()
    step = ModelStep(ModelStepConfig(runtime="m"), model_runtimes={"m": runtime})
    wiring = wire({"rate": step}, inputs=[PROMPT])
    for _ in range(2):  # two event loops, as two `asyncio.run`s of a host make
        run = asyncio.run(Executor().run(wiring, {PROMPT: "rate it"}))
        assert run.rows(MODEL_CALL)[0].text == "ok"
    assert runtime.closed_in == runtime.called_in and len(set(runtime.closed_in)) == 2


class _Replies:
    """A model runtime that answers every call with one record, as given."""

    def __init__(self, call: ModelCall) -> None:
        self._call = call

    def check(self, model: str | None, *, uses: frozenset[str] = frozenset()) -> None:
        pass

    async def call(self, request: Any) -> ModelCall:
        return self._call


@pytest.mark.parametrize(
    ("reply", "reason", "said", "fix"),
    [
        (
            ModelCall(text="The answer is", finish_reason="length"),
            "failed",
            "cut off at max_tokens",
            "max_tokens",
        ),
        (
            ModelCall(text="I can't help.", finish_reason="refusal", refusal="I can't help."),
            "refused",
            'refused: "I can\'t help."',
            "prompt",
        ),
        (ModelCall(text="", finish_reason="content_filter"), "refused", "withheld", "prompt"),
        (ModelCall(text="", finish_reason="stop"), "failed", "empty", "prompt"),
        (ModelCall(text="{}", finish_reason="tool_call"), "failed", "asked for a tool", "tool"),
    ],
)
async def test_a_reply_that_is_not_a_whole_answer_fails_the_step_saying_why(
    reply: ModelCall, reason: str, said: str, fix: str
) -> None:
    """A reply cut at max_tokens, refused, withheld or empty never stands on the board
    as an answer, for a consumer to take as one. The step fails with the runtime's
    ``refused`` or ``failed`` reason and says which."""
    step = ModelStep(ModelStepConfig(runtime="m"), model_runtimes={"m": _Replies(reply)})
    with pytest.raises(ModelRuntimeError) as e:
        await step.run(Inputs({PROMPT: ("rate it",)}), RunContext("r", "rate"))
    assert e.value.reason == reason and e.value.kind == "component"
    assert said in str(e.value) and fix in (e.value.fix or "")
    assert e.value.details["finish_reason"] == reply.finish_reason


async def test_a_whole_answer_or_one_whose_runtime_does_not_say_is_the_reply() -> None:
    """A runtime that reports no finish reason (``None``) is not taken to have cut the
    reply; the row keeps the ``None`` for a reader to see."""
    for finish in ("stop", None):
        runtime = _Replies(ModelCall(text="4", finish_reason=finish))
        step = ModelStep(ModelStepConfig(runtime="m"), model_runtimes={"m": runtime})
        out = await step.run(Inputs({PROMPT: ("rate it",)}), RunContext("r", "rate"))
        assert (out[MODEL_CALL].text, out[MODEL_CALL].finish_reason) == ("4", finish)


class _Around(RecordingObserver):
    """Records events, and which spans of work it was let into, while the runtime worked."""

    def __init__(self) -> None:
        super().__init__()
        self.entered: list[str] = []

    def around(self, event: Event) -> Any:
        self.entered.append(event.name)
        return nullcontext(None)


async def test_a_call_made_outside_a_step_takes_the_step_s_own_path() -> None:
    """A caller that calls a model runtime itself (ix's ``model-call`` trial, its judge)
    could record the call's session row, and nothing else: no ``matrix.model`` events, so no
    span for the runtime's own spans to nest under. ``call_model`` is the model step's path,
    public: the start and end events, each observer's ``around`` entered while the runtime
    works, and the session row whether the call replied or failed (none outside a run)."""
    observer = _Around()
    runtime = MockModelRuntime(MockModelRuntimeConfig(default="4"))
    request = ModelRequest.from_prompt("2 + 2?", model="small")
    call = await call_model(runtime, request, name="m", observers=[observer])
    assert call.text == "4" and call.session is None  # outside a run, no row
    start, end = observer.events
    assert (start.name, end.name) == ("matrix.model.start", "matrix.model.end")
    assert start.span == end.span and start.fields == {"runtime": "m", "model": "small"}
    assert end.fields["status"] == "completed" and end.fields["runtime"] == "m"
    assert observer.entered == ["matrix.model.start"]

    class Refusing:
        def check(self, model: str | None, *, uses: frozenset[str] = frozenset()) -> None:
            return None

        async def call(self, request: ModelRequest) -> ModelCall:
            raise ModelRuntimeError("slow down", reason="rate_limited")

    failed = _Around()
    with pytest.raises(ModelRuntimeError, match="slow down"):
        await call_model(Refusing(), request, name="m", observers=[failed])
    ended = failed.events[-1]
    assert (ended.fields["status"], ended.fields["reason"]) == ("failed", "rate_limited")
