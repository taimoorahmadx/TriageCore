// Searchable single-select (shadcn combobox pattern: Popover + Command) for long lists such as
// 574 mutants or 208 CI cases.
import { Check, ChevronsUpDown } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

export interface PickerOption {
  value: string;
  /** Text matched by the search box. */
  keywords: string;
  render: React.ReactNode;
}

export interface PickerGroup {
  heading: string;
  options: PickerOption[];
}

export function Picker({
  groups,
  value,
  onChange,
  placeholder,
  searchPlaceholder,
  renderValue,
  disabled,
  id,
}: {
  groups: PickerGroup[];
  value: string | null;
  onChange: (value: string) => void;
  placeholder: string;
  searchPlaceholder: string;
  renderValue: (value: string) => React.ReactNode;
  disabled?: boolean;
  id?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          id={id}
          variant="outline"
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          className="h-auto min-h-9 w-full justify-between py-1.5 font-normal"
        >
          <span className={cn("min-w-0 truncate text-left", !value && "text-muted-foreground")}>
            {value ? renderValue(value) : placeholder}
          </span>
          <ChevronsUpDown className="opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-(--radix-popover-trigger-width) p-0" align="start">
        <Command>
          <CommandInput placeholder={searchPlaceholder} />
          <CommandList className="max-h-80">
            <CommandEmpty>Nothing matches.</CommandEmpty>
            {groups
              .filter((g) => g.options.length > 0)
              .map((g) => (
                <CommandGroup key={g.heading} heading={g.heading}>
                  {g.options.map((o) => (
                    <CommandItem
                      key={`${g.heading}:${o.value}`}
                      value={`${g.heading}:${o.value}`}
                      keywords={[o.keywords]}
                      onSelect={() => {
                        onChange(o.value);
                        setOpen(false);
                      }}
                    >
                      <Check className={cn("shrink-0", value === o.value ? "opacity-100" : "opacity-0")} />
                      <div className="min-w-0 flex-1">{o.render}</div>
                    </CommandItem>
                  ))}
                </CommandGroup>
              ))}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
