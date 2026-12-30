"""EOF-safe input helpers used across MistHelper and its src/ packages.

This module is the canonical home of the ``InputUtils`` class after
initiative 1015 T-09. ``MistHelper.py`` re-exports the class so historical
``MistHelper.InputUtils`` / ``mh.InputUtils`` callers keep working
transparently -- the re-exported symbol is the same class, not a
delegator.

The ``ensure_tqdm_available()`` probe was retained for the single call
site in ``src/foundation/support/refactors/main_entrypoint.py``. Since initiative 1015 T-14
made ``tqdm`` resolve through ``src.foundation.support.utils.tqdm_wrapper`` at import time
(with a no-op fallback when the real package is missing), no runtime
rebinding of a module global is required -- the probe simply reports
whether the real ``tqdm`` package is active.

Issue: https://github.com/jmorrison-juniper/MistHelper/issues/433 (Phase C).
"""

from __future__ import annotations  # Enable PEP 604 union syntax on Python 3.13.

import logging  # Used by every action-log line below per the project's NON-NEGOTIABLE rule.
import sys
from collections.abc import Generator  # Type the scoped prompt-answer context.
from contextlib import contextmanager  # Keep browser answers scoped to one operation.
from contextvars import ContextVar  # Keep concurrent operation answers isolated.

from src.foundation.support.utils.tqdm_wrapper import (
    tqdm as _tqdm,
)  # Canonical tqdm handle (T-14) for the availability probe.

logger = logging.getLogger(__name__)  # WHY: keep log records tied to this module.
_CONTEXT_ANSWERS: ContextVar[dict[str, str] | None] = ContextVar("misthelper_input_context_answers", default=None)


class InputUtils:
    """Centralized input handling utilities (canonical home in ``src/foundation/support/utils/``).

    ``MistHelper.py`` re-exports this class so ``MistHelper.InputUtils``
    callers keep working without a delegator.
    """

    @staticmethod
    def ensure_tqdm_available() -> bool:
        """Return True when the real ``tqdm`` package is active. False when the wrapper's fallback is in use.

        The rebind dance that lived in ``MistHelper.InputUtils`` before
        initiative 1015 T-09 is no longer needed: T-14 made
        ``src.foundation.support.utils.tqdm_wrapper`` resolve the real ``tqdm`` at import
        time and expose a no-op iterable-passthrough when the package is
        missing. Callers still invoke this probe for its logging side
        effect. The return value is informational.
        """
        if hasattr(_tqdm, "__module__") and _tqdm.__module__.startswith("tqdm"):  # Real tqdm package is active.
            logger.debug("ensure_tqdm_available: real tqdm package is active")  # Action-log the healthy path.
            return True  # Progress bars are functional.
        logger.warning(  # Warn once that progress bars are degraded to the no-op fallback.
            "ensure_tqdm_available: tqdm fallback in use - progress bars will be disabled"
        )
        return False  # Caller may proceed without progress bars.

    @staticmethod
    def safe_input(
        prompt: str,
        default_value: str = "",
        allow_empty: bool = True,
        context: str = "unknown",
        *,
        exact_terminal: bool = False,
    ) -> str:
        """Trim ordinary input. Exact terminal decisions never use defaults or queued answers."""
        logger.debug("safe_input entered (context=%s)", context)  # Action-log entry per project rule.
        if exact_terminal:
            return InputUtils._terminal_line(prompt)
        context_answers = _CONTEXT_ANSWERS.get()  # Read only the answers scoped to this operation.
        if context_answers is not None and context not in context_answers:
            raise EOFError(f"No browser answer supplied for prompt context: {context}")
        try:
            if context_answers is not None:  # Match answers by prompt identity.
                user_input = context_answers[context].strip()  # Keep skipped prompts from shifting later answers.
            else:
                user_input = input(prompt).strip()  # Preserve the ordinary CLI and queued-input path.
        except EOFError:  # Stream closed (Ctrl+D, broken pipe, SSH disconnect).
            return InputUtils._handle_eof(context, default_value)  # Degrade gracefully to the default.
        except KeyboardInterrupt:  # Operator pressed Ctrl+C to abort the prompt.
            return InputUtils._handle_interrupt(context)  # Acknowledge cancellation to caller.
        if not user_input:  # Blank entry -- dispatch to the empty-value resolver.
            return InputUtils._handle_empty(default_value, allow_empty, context)  # Return default/empty per policy.
        logger.debug("safe_input returned non-empty value (context=%s)", context)  # Action-log normal path.
        return user_input  # Normal path: return the trimmed user response.

    @staticmethod
    def has_named_answers() -> bool:
        """Distinguish fixed browser answers from a terminal that can retry a prompt."""
        return _CONTEXT_ANSWERS.get() is not None  # An empty map also prohibits interactive input.

    @staticmethod
    def show_operator(message: str, *values: object, private: bool = False) -> bool:
        """Show public notices to the current run and private reviews only to an attached terminal."""
        from contextvars import copy_context  # A positional portal queue sets the answer context to None.

        from src.foundation.support.utils.console import echo  # Use the normal terminal and log path for public text.

        if _CONTEXT_ANSWERS in copy_context():  # A portal worker never owns the process terminal.
            if not private:  # The portal captures public records through its run log handler.
                logger.info(message, *values)  # Leave the private data in the report.
            return not private  # A hidden review must not authorize a correction.
        if not private:  # Public instructions and counts are safe to redirect.
            echo(message, *values)  # Preserve the normal console filter and log copy.
            return True  # The operator received the notice.
        if not (sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty()):  # Never log private rows.
            logger.debug("Skipped a private review without an interactive terminal.")  # Explain the missing display.
            return False  # Do not send customer data to an output file or worker log.
        print(message % values if values else message, flush=True)  # Show the review before any decision.
        return True  # Only an attached operator can review these values.

    @staticmethod
    def _terminal_line(prompt: str) -> str:
        """Read a complete terminal line without the portal hook on builtins.input."""
        logger.info("Requesting an exact terminal decision.")
        try:
            if _CONTEXT_ANSWERS.get() is not None or not sys.stdin or not sys.stdout:
                raise EOFError
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise EOFError
            print(prompt, end="", flush=True)
            line = sys.stdin.readline()
            if not line.endswith("\n"):  # A disconnect can leave an apparently valid partial line.
                raise EOFError
        except (EOFError, KeyboardInterrupt, OSError, ValueError) as error:
            logger.error("The terminal decision stopped with %s.", type(error).__name__)
            return ""
        logger.debug("Received one complete terminal line.")
        return line[:-1]

    @staticmethod
    @contextmanager
    def use_context_answers(answers: dict[str, str] | None) -> Generator[None]:
        """Scope browser answers by prompt context so optional prompts cannot shift them."""
        token = _CONTEXT_ANSWERS.set(answers)  # Isolate this operation from other worker threads.
        try:
            yield  # Keep the named answers active while the operation prompts.
        finally:
            _CONTEXT_ANSWERS.reset(token)  # Restore the prior answer map after every exit path.

    @staticmethod
    def prompt_msp_id() -> str | None:
        """Ask the operator for an MSP identifier and reject an empty answer.

        Why:
            MistHelper caches an org identifier and a site identifier, but it
            caches no MSP identifier. Every MSP-scoped menu therefore asks for
            the value. One method keeps the prompt text, the trim, and the abort
            rule identical across those menus.

        Returns:
            The trimmed MSP identifier, or None when the operator declines. An
            empty answer, an EOF, and a Ctrl+C all reach this method as an empty
            string, so all three return None.
        """
        logger.info("Prompting the operator for the MSP identifier")  # Action log before the prompt.
        value = InputUtils.safe_input(
            "Enter MSP ID: ",
            allow_empty=False,  # An empty identifier cannot build the API path.
            context="input_utils.msp_id",
        ).strip()
        logger.debug("Completed the MSP prompt with value_present=%s", bool(value))  # Result trace.
        if not value:  # A blank answer, an EOF, or an interrupt must abort before any API call.
            logger.info("! No MSP ID supplied. Returning to the menu.")  # User-facing cancel line.
            return None
        return value

    @staticmethod
    def _handle_empty(default_value: str, allow_empty: bool, context: str) -> str:
        """Resolve the empty-input case per default/allow_empty policy."""
        # WHY: extracted to keep safe_input CC<=5 and length<=25 lines.
        if default_value:  # Blank entry but a default is configured.
            logger.debug(  # Action-log the default substitution for traceability.
                "Empty input for %s, using default: '%s'", context, default_value
            )
            return default_value  # Return the caller-supplied default verbatim.
        if allow_empty:  # Blank entry is acceptable here.
            logger.debug("Empty input for %s allowed by caller", context)  # Action-log no-op return.
            return ""  # Return the empty string as-is.
        logger.warning(  # Warn so operator sees that an empty answer is not OK here.
            "Empty input not allowed for %s, returning empty string", context
        )
        return ""  # Signal invalid/empty response to the caller.

    @staticmethod
    def _handle_eof(context: str, default_value: str) -> str:
        """Handle a closed input stream by degrading to ``default_value``.

        Why:
            Extracted from ``safe_input`` to keep it CC<=5 and length<=25.
            Emits at WARNING (not INFO) so the operator sees the disconnect
            notice on the default root-logger config -- previously we relied
            on a raw ``print()``, which #886 Phase 2 (T20) is retiring in
            favour of logger calls across ``src/``.
        """
        logger.warning(  # Uses warning level so it surfaces on the operator terminal.
            "[EOF] Input stream closed during %s. Using default value: '%s'",
            context,
            default_value,
        )
        return default_value  # Degrade gracefully to the default instead of crashing.

    @staticmethod
    def _handle_interrupt(context: str) -> str:
        """Handle a Ctrl+C interrupt by returning an empty sentinel.

        Why:
            Extracted from ``safe_input`` to keep it CC<=5 and length<=25.
            Uses WARNING so the operator sees the acknowledgement without
            needing INFO enabled -- part of the #886 Phase 2 print-to-logger
            migration for ``src/foundation/support/utils/``.
        """
        logger.warning(
            "[INTERRUPT] User interrupted %s. Canceling...", context
        )  # Surface at WARNING so operator sees it.
        return ""  # Return empty so the caller can detect the abort.
