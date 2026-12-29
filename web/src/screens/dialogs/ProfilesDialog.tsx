import { useState } from "react";
import { ApiError, api } from "../../api/client";
import { useAction, useProfiles, type Profile } from "../../api/queries";
import { DEFAULT_LIMITS, LimitsFields, type Limits } from "../../components/LimitsFields";
import { Dialog } from "../../components/Dialog";
import { Table } from "../../components/Table";
import { Tag } from "../../components/Tag";

/** Named limits that many groups share; editing one changes every group that uses it. */
export function ProfilesDialog({ onClose }: { onClose: () => void }) {
  const profiles = useProfiles();
  const [editing, setEditing] = useState<Profile | null>(null);
  const [name, setName] = useState("");
  const [limits, setLimits] = useState<Limits>(DEFAULT_LIMITS);
  const [deleting, setDeleting] = useState<Profile | null>(null);
  const [replacement, setReplacement] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const list = profiles.data ?? [];

  const reset = () => {
    setEditing(null);
    setName("");
    setLimits(DEFAULT_LIMITS);
  };
  const edit = (profile: Profile) => {
    setProblem(null);
    setDeleting(null);
    setEditing(profile);
    setName(profile.name);
    setLimits(profile.limits);
  };
  const ask = (profile: Profile) => {
    setProblem(null);
    reset();
    setReplacement("");
    setDeleting(profile);
  };

  const save = useAction(
    async () => {
      setProblem(null);
      try {
        if (editing) await api.put(`/profiles/${editing.id}`, { name, limits });
        else await api.post("/profiles", { name, limits });
        reset();
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không lưu được");
      }
    },
    ["profiles", "groups"],
  );
  const remove = useAction(
    async (profile: Profile) => {
      setProblem(null);
      try {
        const query = replacement ? `?replacement=${replacement}` : "";
        await api.del(`/profiles/${profile.id}${query}`);
        setDeleting(null);
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không xóa được");
      }
    },
    ["profiles", "groups"],
  );

  const needsReplacement = deleting !== null && deleting.group_count > 0;

  return (
    <Dialog title="Bộ cấu hình" onClose={onClose} wide>
      <p className="muted">
        Một bộ cấu hình dùng chung cho nhiều nhóm; sửa bộ thì mọi nhóm đang dùng nó đổi theo.
      </p>
      <Table
        label="Danh sách bộ cấu hình"
        head={
          <>
            <th>Tên</th>
            <th>Giới hạn</th>
            <th>Số nhóm</th>
            <th>Thao tác</th>
          </>
        }
      >
        {list.map((profile) => (
          <tr key={profile.id}>
            <td>
              {profile.name} {profile.is_default && <Tag tone="mute">Mặc định</Tag>}
            </td>
            <td className="muted">
              {profile.limits.max_posts} bài · {Math.round(profile.limits.step_seconds / 60)} phút
            </td>
            <td>{profile.group_count}</td>
            <td className="row-actions">
              <button type="button" aria-label={`Sửa ${profile.name}`} onClick={() => edit(profile)}>
                Sửa
              </button>
              <button
                type="button"
                className="danger"
                aria-label={`Xóa ${profile.name}`}
                disabled={profile.is_default}
                onClick={() => ask(profile)}
              >
                Xóa
              </button>
            </td>
          </tr>
        ))}
      </Table>

      {deleting && (
        <div className="panel">
          <h3>Xóa bộ “{deleting.name}”</h3>
          {needsReplacement ? (
            <div className="field">
              <label htmlFor="profile-replacement">Bộ thay thế</label>
              <select
                id="profile-replacement"
                value={replacement}
                onChange={(event) => setReplacement(event.target.value)}
              >
                <option value="">Chọn bộ thay thế</option>
                {list
                  .filter((profile) => profile.id !== deleting.id)
                  .map((profile) => (
                    <option key={profile.id} value={profile.id}>
                      {profile.name}
                    </option>
                  ))}
              </select>
              <p className="muted">
                {deleting.group_count} nhóm đang dùng bộ này sẽ chuyển sang bộ thay thế.
              </p>
            </div>
          ) : (
            <p className="muted">Chưa có nhóm nào dùng bộ này.</p>
          )}
          <div className="actions">
            <button type="button" onClick={() => setDeleting(null)}>
              Không xóa
            </button>
            <button
              type="button"
              className="danger"
              disabled={(needsReplacement && replacement === "") || remove.isPending}
              onClick={() => remove.mutate(deleting)}
            >
              Xóa bộ
            </button>
          </div>
        </div>
      )}

      <h3>{editing ? `Sửa bộ “${editing.name}”` : "Bộ mới"}</h3>
      <div className="field">
        <label htmlFor="profile-name">Tên bộ cấu hình</label>
        <input
          id="profile-name"
          type="text"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </div>
      <LimitsFields value={limits} onChange={setLimits} />
      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      <div className="actions">
        {editing && (
          <button type="button" onClick={reset}>
            Hủy sửa
          </button>
        )}
        <button
          type="button"
          className="primary"
          disabled={save.isPending}
          onClick={() => save.mutate(undefined)}
        >
          {editing ? "Lưu thay đổi" : "Tạo bộ"}
        </button>
      </div>
    </Dialog>
  );
}
