// Temporary body for screens that later checkpoints build (C2: Runs, Run detail, New run;
// C3: Results, Policy). Deleted once every screen exists.
import { Construction } from "lucide-react";

import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";

export function Placeholder({ checkpoint }: { checkpoint: string }) {
  return (
    <Empty className="border border-dashed">
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <Construction />
        </EmptyMedia>
        <EmptyTitle>Not built yet</EmptyTitle>
        <EmptyDescription>Scheduled for checkpoint {checkpoint}.</EmptyDescription>
      </EmptyHeader>
    </Empty>
  );
}
