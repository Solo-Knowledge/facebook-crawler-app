import type { ReactNode } from "react";
import { Tag } from "../components/Tag";
import { PENDING, type PendingKey } from "./features";
import { SampleBanner } from "./SampleBanner";

/**
 * Marks a part of the screen that is not built yet. Everything inside is locked by a disabled
 * fieldset, so nothing in it can send a request. `sample` says its content is made up:
 * "page" keeps the banner in view while scrolling, "card" puts it at both ends of the block.
 */
export function Pending({
  feature,
  sample,
  children,
}: {
  feature: PendingKey;
  sample?: "page" | "card";
  children: ReactNode;
}) {
  return (
    <div className="pending" data-pending={feature}>
      <p className="pending-label">
        <Tag tone="warn">Chưa triển khai</Tag> <span>{PENDING[feature].title}</span>
      </p>
      {sample && <SampleBanner sticky={sample === "page"} />}
      <fieldset disabled>{children}</fieldset>
      {sample && <SampleBanner />}
    </div>
  );
}
