import { useId, useState } from "react";
import type { Schemas } from "../api/client";

export type Limits = Schemas["LimitsBody"];

/** The limits of the app when nothing else is chosen (the default profile of the design). */
export const DEFAULT_LIMITS: Limits = {
  max_posts: 50,
  max_scrolls: 50,
  max_comments_per_post: 100,
  comment_posts: 20,
  step_seconds: 900,
};

/** Reading comments is on again with this many posts. */
const COMMENT_POSTS_ON = 20;

/**
 * A whole number from 1 up. What is typed stays in the box while it is edited; an empty box or a
 * number below 1 is never passed on, and leaving the box shows the last good number again.
 */
function NumberField({
  id,
  label,
  value,
  onChange,
}: {
  id: string;
  label: string;
  value: number;
  onChange: (next: number) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="number"
        min={1}
        value={draft ?? value}
        onChange={(event) => {
          setDraft(event.target.value);
          const next = Math.floor(Number(event.target.value));
          if (Number.isFinite(next) && next >= 1) onChange(next);
        }}
        onBlur={() => setDraft(null)}
      />
    </div>
  );
}

/** The five limits of a crawl. The time shows in minutes and is stored in seconds. */
export function LimitsFields({
  value,
  onChange,
}: {
  value: Limits;
  onChange: (next: Limits) => void;
}) {
  const id = useId();
  const set = (patch: Partial<Limits>) => onChange({ ...value, ...patch });
  const commentsOn = value.comment_posts > 0;
  return (
    <div className="grid">
      <NumberField
        id={`${id}-posts`}
        label="Số bài mỗi lượt"
        value={value.max_posts}
        onChange={(max_posts) => set({ max_posts })}
      />
      <NumberField
        id={`${id}-scrolls`}
        label="Số lần cuộn mỗi lượt"
        value={value.max_scrolls}
        onChange={(max_scrolls) => set({ max_scrolls })}
      />
      <NumberField
        id={`${id}-minutes`}
        label="Thời gian tối đa mỗi lượt (phút)"
        value={Math.round(value.step_seconds / 60)}
        onChange={(minutes) => set({ step_seconds: minutes * 60 })}
      />
      <NumberField
        id={`${id}-per-post`}
        label="Bình luận tối đa mỗi bài"
        value={value.max_comments_per_post}
        onChange={(max_comments_per_post) => set({ max_comments_per_post })}
      />
      <label className="inline">
        <input
          type="checkbox"
          checked={commentsOn}
          onChange={(event) => set({ comment_posts: event.target.checked ? COMMENT_POSTS_ON : 0 })}
        />{" "}
        Đọc bình luận
      </label>
      {commentsOn && (
        <NumberField
          id={`${id}-comment-posts`}
          label="Số bài đọc bình luận mỗi lượt"
          value={value.comment_posts}
          onChange={(comment_posts) => set({ comment_posts })}
        />
      )}
    </div>
  );
}
