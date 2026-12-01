"use client";

import * as React from "react";

import { cn } from "@nexus/ui";

export type Choice<V extends string> = { value: V; label: string; icon?: React.ReactNode };

/**
 * Spec 087: a small radio group for the opaque «Nuevo ticket» dialog. Not the
 * `SegmentedControl` of @nexus/ui, which is glass: in this console glass is only
 * for navigation, and a dialog is opaque. Native radios, so the arrows move
 * between options and the group reads as one question.
 */
export function ChoiceGroup<V extends string>({
  label,
  name,
  value,
  onChange,
  choices,
  className,
}: {
  label: string;
  name: string;
  value: V;
  onChange: (value: V) => void;
  choices: Choice<V>[];
  className?: string;
}) {
  const labelId = React.useId();
  return (
    <div className={cn("flex min-w-0 flex-col gap-(--space-inline)", className)}>
      <span id={labelId} className="text-sm font-medium">
        {label}
      </span>
      <div role="radiogroup" aria-labelledby={labelId} className="flex min-w-0 flex-wrap gap-2">
        {choices.map((choice) => (
          <label
            key={choice.value}
            className={cn(
              "inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-md border border-border bg-background px-3 text-sm text-foreground transition-colors duration-(--duration-hover)",
              "hover:bg-muted has-checked:border-ring has-checked:bg-accent has-checked:font-medium has-checked:text-accent-foreground",
              "has-focus-visible:ring-2 has-focus-visible:ring-ring",
            )}
          >
            <input
              type="radio"
              name={name}
              value={choice.value}
              checked={value === choice.value}
              onChange={() => onChange(choice.value)}
              className="sr-only"
            />
            {choice.icon ? <span aria-hidden="true" className="flex [&_svg]:size-4">{choice.icon}</span> : null}
            <span>{choice.label}</span>
          </label>
        ))}
      </div>
    </div>
  );
}
