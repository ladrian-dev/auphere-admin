"use client";

import * as React from "react";

import { Button } from "./button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "./dialog";
import { Input } from "./input";
import { Label } from "./label";
import { splitTemplate, useUiCopy } from "./ui-copy";

type ConfirmDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: React.ReactNode;
  description?: React.ReactNode;
  confirmLabel?: React.ReactNode;
  cancelLabel?: React.ReactNode;
  /** Destructive styling + the confirm button waits for ``typeToConfirm``. */
  destructive?: boolean;
  /**
   * When set, the user must type this exact string (e.g. the client's
   * name) before the confirm button enables. Irreversible actions only.
   */
  typeToConfirm?: string;
  typeToConfirmLabel?: React.ReactNode;
  /** Async allowed; the dialog shows a pending state and closes on resolve. */
  onConfirm: () => void | Promise<void>;
  /** Error message from a failed confirm — shown inline, form is kept. */
  error?: React.ReactNode;
  /** Extra fields shown under the description (e.g. the reason an audited action asks for). */
  children?: React.ReactNode;
  /** Keeps the confirm button disabled while the extra fields are not valid. */
  confirmDisabled?: boolean;
  /**
   * Where focus goes on close, when what opened the dialog no longer exists (the confirmed
   * action removed it). Nothing returned: focus goes back to what opened it, as usual.
   */
  returnFocus?: () => HTMLElement | null | undefined;
};

/**
 * The one confirmation dialog. Escape, the overlay and the × cancel; Enter
 * confirms (when enabled); focus lands on the least destructive control.
 * The × does what Escape does, also while the confirm is in flight: a slow
 * action must never leave a dialog with no way out (AU-6 and AU-5, 2026-12-07).
 */
function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel: confirmLabelProp,
  cancelLabel: cancelLabelProp,
  destructive = false,
  typeToConfirm,
  typeToConfirmLabel,
  onConfirm,
  error,
  children,
  confirmDisabled = false,
  returnFocus,
}: ConfirmDialogProps) {
  const copy = useUiCopy();
  const confirmLabel = confirmLabelProp ?? copy.confirm;
  const cancelLabel = cancelLabelProp ?? copy.cancel;
  const [typed, setTyped] = React.useState("");
  const [pending, setPending] = React.useState(false);
  const inputId = React.useId();
  // Focus starts on Cancel through base-ui, never with `autoFocus`: React would
  // focus it while the dialog mounts, before base-ui saves what had the focus,
  // so base-ui saved Cancel and, on close, had nothing left to go back to.
  const cancelRef = React.useRef<HTMLButtonElement>(null);

  React.useEffect(() => {
    if (!open) {
      setTyped("");
      setPending(false);
    }
  }, [open]);

  const enabled =
    !pending && !confirmDisabled && (typeToConfirm ? typed.trim() === typeToConfirm : true);

  async function confirm() {
    if (!enabled) return;
    setPending(true);
    try {
      await onConfirm();
    } finally {
      setPending(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => onOpenChange(next)}>
      <DialogContent
        aria-busy={pending || undefined}
        initialFocus={cancelRef}
        finalFocus={() => returnFocus?.() ?? true}
      >
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          {description ? <DialogDescription>{description}</DialogDescription> : null}
        </DialogHeader>
        {children ? <div className="grid gap-2">{children}</div> : null}
        {typeToConfirm ? (
          <form
            className="grid gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void confirm();
            }}
          >
            <Label htmlFor={inputId}>
              {typeToConfirmLabel ?? (
                <>
                  {splitTemplate(copy.typeToConfirm)[0]}
                  <span className="font-mono font-semibold">{typeToConfirm}</span>
                  {splitTemplate(copy.typeToConfirm)[1]}
                </>
              )}
            </Label>
            <Input
              id={inputId}
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              autoComplete="off"
              spellCheck={false}
              aria-invalid={error ? true : undefined}
            />
          </form>
        ) : null}
        {error ? (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        ) : null}
        <DialogFooter>
          <Button ref={cancelRef} variant="outline" onClick={() => onOpenChange(false)} disabled={pending}>
            {cancelLabel}
          </Button>
          <Button
            variant={destructive ? "destructive" : "default"}
            onClick={() => void confirm()}
            disabled={!enabled}
          >
            {confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export { ConfirmDialog, type ConfirmDialogProps };
