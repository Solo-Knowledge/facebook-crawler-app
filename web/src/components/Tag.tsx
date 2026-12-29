import type { ReactNode } from "react";
import type { Tone } from "../format";

export function Tag({ tone = "mute", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`tag tag-${tone}`}>{children}</span>;
}
