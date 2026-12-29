import { useState } from "react";
import { usePost, useRun, useRunPosts, type Post, type Run } from "../api/queries";
import type { Schemas } from "../api/client";
import { Dialog } from "../components/Dialog";
import { Table } from "../components/Table";
import { Tag } from "../components/Tag";
import { CHANGE_TEXT, RESULT_TONE, excerpt, formatDuration, formatTime } from "../format";
import { hrefOf } from "../route";

function attention(run: Run): string[] {
  const out: string[] = [];
  const feed = run.steps.find((s) => s.kind === "DISCOVER")?.counts ?? {};
  const comments = run.steps.find((s) => s.kind === "COMMENTS")?.counts ?? {};
  const add = (n: number | undefined, text: string) => {
    if (n) out.push(`${n} ${text}`);
  };
  add(feed["unreadable_posts"], "bài không đọc được");
  add(feed["truncated_posts"], "bài bị cắt chữ");
  add(comments["unreadable_comments"], "bình luận không đọc được");
  add(comments["foreign_comments"], "bình luận của bài khác lẫn vào");
  add(comments["truncated_comments"], "bình luận bị cắt chữ");
  return out;
}

function Summary({ run }: { run: Run }) {
  const feed = run.steps.find((s) => s.kind === "DISCOVER");
  const comments = run.steps.find((s) => s.kind === "COMMENTS");
  const f = feed?.counts ?? {};
  const c = comments?.counts ?? {};
  const tag = (step: Run["steps"][number] | undefined) =>
    step ? (
      <Tag tone={step.result ? (RESULT_TONE[step.result] ?? "mute") : "accent"}>{step.label}</Tag>
    ) : (
      <span className="muted">Không có</span>
    );
  return (
    <section aria-label="Kết quả" className="panel">
      <dl className="facts">
        <dt>Bài</dt>
        <dd>
          {tag(feed)}{" "}
          {feed &&
            `${f["posts"] ?? 0} bài: ${f["new"] ?? 0} mới, ${f["changed"] ?? 0} có thay đổi, ${f["unchanged"] ?? 0} không đổi`}
        </dd>
        <dt>Bình luận</dt>
        <dd>
          {tag(comments)}{" "}
          {comments &&
            `${c["comments"] ?? 0} bình luận ở ${c["comment_posts_done"] ?? 0} bài` +
              (c["capped_posts"] ? `. ${c["capped_posts"]} bài chạm giới hạn bình luận` : "")}
        </dd>
        <dt>Dừng vì</dt>
        <dd>{feed?.reason_text || "Chưa rõ"}</dd>
        {comments && comments.reason_text !== "" && (
          <>
            <dt>Bình luận dừng vì</dt>
            <dd>{comments.reason_text}</dd>
          </>
        )}
      </dl>
    </section>
  );
}

type Comment = Schemas["CommentOut"];

/** Replies sit right after their parent, one level further in. */
function arrange(comments: Comment[]): { comment: Comment; depth: number }[] {
  const children = new Map<string | null, Comment[]>();
  const ids = new Set(comments.map((c) => c.id));
  for (const comment of comments) {
    const key = comment.parent_id && ids.has(comment.parent_id) ? comment.parent_id : null;
    children.set(key, [...(children.get(key) ?? []), comment]);
  }
  const out: { comment: Comment; depth: number }[] = [];
  const visit = (parent: string | null, depth: number) => {
    for (const comment of children.get(parent) ?? []) {
      out.push({ comment, depth });
      visit(comment.id, depth + 1);
    }
  };
  visit(null, 0);
  return out;
}

/** A link only for an https address; anything else (a `javascript:` one, say) stays plain text. */
function FacebookLink({ permalink }: { permalink: string }) {
  if (!permalink.startsWith("https://")) return <span>{permalink}</span>;
  return (
    <a href={permalink} target="_blank" rel="noreferrer">
      Mở trên Facebook
    </a>
  );
}

function PostDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const detail = usePost(id);
  const post = detail.data?.post;
  const comments = detail.data?.comments ?? [];
  return (
    <Dialog title="Chi tiết bài" onClose={onClose} wide>
      {detail.isPending && <p className="muted">Đang tải…</p>}
      {detail.isError && (
        <p role="alert" className="notice notice-bad">
          Không tải được bài này
        </p>
      )}
      {post && (
        <>
          <p className="muted">
            {post.author ?? "Không rõ tác giả"} ·{" "}
            {post.published_at ? formatTime(post.published_at) : (post.published_at_raw ?? "")}{" "}
            ·{" "}
            <FacebookLink permalink={post.permalink} />
          </p>
          {/* Plain text only: what Facebook sent is never run as HTML. */}
          <p className="post-text">{post.content ?? "(không có nội dung)"}</p>
          <h3>Bình luận ({comments.length})</h3>
          {comments.length === 0 && <p className="muted">Chưa lưu bình luận nào.</p>}
          {arrange(comments).map(({ comment, depth }) => (
            <article
              key={comment.id}
              className="comment"
              style={{ marginLeft: depth * 28 }}
              data-depth={depth}
            >
              <div className="muted">
                {comment.author ?? "Không rõ tác giả"} ·{" "}
                {comment.published_at
                  ? formatTime(comment.published_at)
                  : (comment.published_at_raw ?? "")}
              </div>
              <p className="post-text">{comment.content ?? "(không có nội dung)"}</p>
            </article>
          ))}
        </>
      )}
    </Dialog>
  );
}

function PostRow({ post, onOpen }: { post: Post; onOpen: () => void }) {
  const change = CHANGE_TEXT[post.change] ?? { text: post.change, tone: "mute" as const };
  const shown = excerpt(post.content);
  return (
    <tr>
      <td>
        <button type="button" className="link" aria-label={`Xem bài ${shown}`} onClick={onOpen}>
          {shown}
        </button>
        <div>
          <Tag tone={change.tone}>{change.text}</Tag>
          {post.truncated && <Tag tone="warn">Bị cắt chữ</Tag>}
        </div>
      </td>
      <td>{post.author ?? "Không rõ"}</td>
      <td>{post.published_at ? formatTime(post.published_at) : (post.published_at_raw ?? "")}</td>
      <td>{post.comment_count}</td>
      <td>{post.media_count}</td>
      <td>
        <FacebookLink permalink={post.permalink} />
      </td>
    </tr>
  );
}

export function RunDetail({ id }: { id: string }) {
  const run = useRun(id);
  const posts = useRunPosts(id);
  const [open, setOpen] = useState<string | null>(null);

  if (run.isError) {
    return (
      <section>
        <h1>Lượt chạy</h1>
        <p role="alert" className="notice notice-bad">
          Không có lượt chạy này.
        </p>
        <a href={hrefOf("luot-chay")}>Về danh sách lượt chạy</a>
      </section>
    );
  }
  if (!run.data) return <p className="muted">Đang tải…</p>;
  const data = run.data;
  const notes = attention(data);
  return (
    <section>
      <p>
        <a href={hrefOf("luot-chay")}>← Lượt chạy</a>
      </p>
      <h1>{data.group_name}</h1>
      <p className="muted">
        {data.session_name || "Không rõ session"} · {formatTime(data.started_at)}, {formatDuration(data.started_at, data.finished_at)}
      </p>
      <Summary run={data} />
      <section aria-label="Cần chú ý" className="panel">
        <h2>Cần chú ý</h2>
        {notes.length === 0 ? (
          <p className="muted">Không có gì cần chú ý</p>
        ) : (
          <ul>
            {notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        )}
      </section>
      <h2>Bài đã gặp</h2>
      {posts.isSuccess && posts.data.length === 0 ? (
        <p className="empty">Lượt này chưa lưu bài nào.</p>
      ) : (
        <Table
          label="Bài đã gặp"
          head={
            <>
              <th>Nội dung</th>
              <th>Tác giả</th>
              <th>Đăng lúc</th>
              <th>Bình luận</th>
              <th>Ảnh/video</th>
              <th>Liên kết</th>
            </>
          }
        >
          {(posts.data ?? []).map((post) => (
            <PostRow key={post.id} post={post} onOpen={() => setOpen(post.id)} />
          ))}
        </Table>
      )}
      {open && <PostDialog id={open} onClose={() => setOpen(null)} />}
    </section>
  );
}
