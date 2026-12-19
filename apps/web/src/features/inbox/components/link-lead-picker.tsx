"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Loader2, UserPlus } from "@/icons";
import { useLeads } from "@/features/leads/hooks/use-leads";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { useLinkConversationToLead } from "../hooks/use-inbox-actions";

export interface LinkLeadPickerProps {
  conversationId: string;
  /** The lead the thread hangs on now (the placeholder for an unknown sender). */
  currentLeadId: string;
}

/** For mail from an unknown sender (say, a colleague of the lead answering
 * from another address): search the CRM and move the thread onto the real
 * lead. */
export function LinkLeadPicker({ conversationId, currentLeadId }: LinkLeadPickerProps): React.ReactElement {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 300);
  const { leads, isFetching } = useLeads({ search: debouncedSearch || undefined, page: 1, page_size: 10 });
  const { linkLead, isLinking } = useLinkConversationToLead();

  async function handleSelect(leadId: string): Promise<void> {
    try {
      await linkLead({ conversationId, leadId });
      setOpen(false);
    } catch {
      // toasted in the mutation's onError
    }
  }

  const options = leads.filter((lead) => lead.id !== currentLeadId);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" disabled={isLinking}>
          {isLinking ? <Loader2 className="size-4 animate-spin" /> : <UserPlus className="size-4" />}
          Link to lead
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-80 p-0" align="end">
        <Command shouldFilter={false}>
          <CommandInput value={search} onValueChange={setSearch} placeholder="Search leads by name or email..." />
          <CommandList>
            <CommandEmpty>{isFetching ? "Searching..." : "No leads found."}</CommandEmpty>
            <CommandGroup>
              {options.map((lead) => (
                <CommandItem key={lead.id} value={lead.id} onSelect={() => void handleSelect(lead.id)}>
                  <div className="flex min-w-0 flex-col">
                    <span className="truncate text-body-sm">{lead.full_name}</span>
                    {lead.email && <span className="truncate text-caption text-muted-foreground">{lead.email}</span>}
                  </div>
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
