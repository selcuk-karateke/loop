"use client";

import { Settings2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverHeader,
  PopoverTitle,
  PopoverTrigger,
} from "@/components/ui/popover";
import { cn } from "@/lib/utils";

type StudioSettingsProps = {
  runId: string;
  onResetDemo: () => void;
};

export function StudioSettings({ runId, onResetDemo }: StudioSettingsProps) {
  return (
    <Popover>
      <PopoverTrigger
        className={cn(buttonVariants({ variant: "ghost", size: "icon" }))}
        aria-label="Einstellungen"
      >
        <Settings2 />
      </PopoverTrigger>
      <PopoverContent align="end" className="w-72 gap-3 p-4">
        <PopoverHeader className="gap-1 p-0">
          <PopoverTitle>Studio-Einstellungen</PopoverTitle>
          <PopoverDescription>
            Prototype — Jobs und Logs sind simuliert, kein Backend.
          </PopoverDescription>
        </PopoverHeader>
        <div className="flex flex-col gap-2">
          <p className="text-xs text-muted-foreground">Run</p>
          <Badge variant="outline" className="w-fit font-mono">
            {runId}
          </Badge>
        </div>
        <Button
          variant="outline"
          size="sm"
          className="w-full"
          type="button"
          onClick={onResetDemo}
        >
          Demo zurücksetzen
        </Button>
      </PopoverContent>
    </Popover>
  );
}
