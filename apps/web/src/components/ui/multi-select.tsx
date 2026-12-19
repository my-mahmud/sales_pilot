"use client";

import { useId, useState } from "react";
import { Check, ChevronsUpDown, X } from "@/icons";
import { cn } from "@/lib/utils";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "./command";
import { Popover, PopoverContent, PopoverTrigger } from "./popover";

export interface MultiSelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface MultiSelectProps {
  options: MultiSelectOption[];
  values: string[];
  onValuesChange: (values: string[]) => void;
  placeholder?: string;
  searchPlaceholder?: string;
  emptyText?: string;
  disabled?: boolean;
  className?: string;
  /** Caps the number of chips shown before collapsing into "+N selected". */
  maxVisibleChips?: number;
}

/** Multi-value searchable select rendered as chips inside the trigger. */
export function MultiSelect({
  options,
  values,
  onValuesChange,
  placeholder = "Select options...",
  searchPlaceholder = "Search...",
  emptyText = "No results found.",
  disabled,
  className,
  maxVisibleChips = 2,
}: MultiSelectProps): React.ReactElement {
  const [open, setOpen] = useState(false);
  const listboxId = useId();

  const toggle = (optionValue: string): void => {
    onValuesChange(
      values.includes(optionValue)
        ? values.filter((v) => v !== optionValue)
        : [...values, optionValue],
    );
  };

  const selectedOptions = options.filter((option) => values.includes(option.value));
  const visible = selectedOptions.slice(0, maxVisibleChips);
  const overflow = selectedOptions.length - visible.length;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={disabled}
          role="combobox"
          aria-expanded={open}
          aria-controls={listboxId}
          className={cn(
            "flex h-9 w-full items-center gap-1.5 overflow-hidden rounded-md border border-input bg-card px-2.5 py-1.5",
            "text-body-md transition-colors duration-fast ease-standard",
            "focus-visible:outline-none focus-visible:border-ring focus-visible:ring-4 focus-visible:ring-ring/15 focus-visible:ring-offset-0",
            "data-[state=open]:border-ring data-[state=open]:ring-4 data-[state=open]:ring-ring/15",
            "disabled:cursor-not-allowed disabled:opacity-50",
            className,
          )}
        >
          {/* Chips stay on one line: they shrink and truncate so the trigger keeps a stable height. */}
          <span className="flex min-w-0 flex-1 items-center gap-1 overflow-hidden">
            {selectedOptions.length === 0 && <span className="truncate text-muted-foreground">{placeholder}</span>}
            {visible.map((option) => (
              <span
                key={option.value}
                title={option.label}
                className="inline-flex min-w-0 shrink items-center gap-1 rounded bg-secondary px-1.5 py-0.5 text-body-sm text-secondary-foreground"
              >
                <span className="truncate">{option.label}</span>
                <span
                  role="button"
                  tabIndex={-1}
                  onClick={(event) => {
                    event.stopPropagation();
                    toggle(option.value);
                  }}
                  className="shrink-0 rounded-sm hover:text-danger"
                  aria-label={`Remove ${option.label}`}
                >
                  <X className="size-3" />
                </span>
              </span>
            ))}
            {overflow > 0 && (
              <span className="shrink-0 rounded bg-secondary px-1.5 py-0.5 text-body-sm text-secondary-foreground">
                +{overflow}
              </span>
            )}
          </span>
          <ChevronsUpDown className="size-4 shrink-0 opacity-50" />
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-[--radix-popover-trigger-width] p-0" align="start">
        <Command id={listboxId}>
          <CommandInput placeholder={searchPlaceholder} />
          <CommandList>
            <CommandEmpty>{emptyText}</CommandEmpty>
            <CommandGroup>
              {options.map((option) => {
                const isSelected = values.includes(option.value);
                return (
                  <CommandItem
                    key={option.value}
                    value={option.label}
                    disabled={option.disabled}
                    onSelect={() => toggle(option.value)}
                  >
                    <span
                      className={cn(
                        "mr-2 flex size-4 items-center justify-center rounded-sm border border-input",
                        isSelected && "border-primary bg-primary text-primary-foreground",
                      )}
                    >
                      {isSelected && <Check className="size-3" />}
                    </span>
                    {option.label}
                  </CommandItem>
                );
              })}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
