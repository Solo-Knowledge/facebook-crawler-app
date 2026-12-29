import { useId } from "react";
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

const whole = (text: string): number => {
  const n = Math.floor(Number(text));
  return Number.isFinite(n) ? n : 0;
};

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
      <div className="field">
        <label htmlFor={`${id}-posts`}>Số bài mỗi lượt</label>
        <input
          id={`${id}-posts`}
          type="number"
          min={1}
          value={value.max_posts}
          onChange={(event) => set({ max_posts: whole(event.target.value) })}
        />
      </div>
      <div className="field">
        <label htmlFor={`${id}-scrolls`}>Số lần cuộn mỗi lượt</label>
        <input
          id={`${id}-scrolls`}
          type="number"
          min={1}
          value={value.max_scrolls}
          onChange={(event) => set({ max_scrolls: whole(event.target.value) })}
        />
      </div>
      <div className="field">
        <label htmlFor={`${id}-minutes`}>Thời gian tối đa mỗi lượt (phút)</label>
        <input
          id={`${id}-minutes`}
          type="number"
          min={1}
          value={Math.round(value.step_seconds / 60)}
          onChange={(event) => set({ step_seconds: whole(event.target.value) * 60 })}
        />
      </div>
      <div className="field">
        <label htmlFor={`${id}-per-post`}>Bình luận tối đa mỗi bài</label>
        <input
          id={`${id}-per-post`}
          type="number"
          min={1}
          value={value.max_comments_per_post}
          onChange={(event) => set({ max_comments_per_post: whole(event.target.value) })}
        />
      </div>
      <label className="inline">
        <input
          type="checkbox"
          checked={commentsOn}
          onChange={(event) => set({ comment_posts: event.target.checked ? COMMENT_POSTS_ON : 0 })}
        />{" "}
        Đọc bình luận
      </label>
      {commentsOn && (
        <div className="field">
          <label htmlFor={`${id}-comment-posts`}>Số bài đọc bình luận mỗi lượt</label>
          <input
            id={`${id}-comment-posts`}
            type="number"
            min={1}
            value={value.comment_posts}
            onChange={(event) => set({ comment_posts: whole(event.target.value) })}
          />
        </div>
      )}
    </div>
  );
}
