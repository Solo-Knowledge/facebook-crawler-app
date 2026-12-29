import { useState } from "react";
import { ApiError, api } from "../../api/client";
import { useAction, useProfiles, type Group } from "../../api/queries";
import { DEFAULT_LIMITS, LimitsFields, type Limits } from "../../components/LimitsFields";
import { Dialog } from "../../components/Dialog";

/** Gives the chosen groups a shared profile, or limits of their own. */
export function GroupConfig({ groups, onClose }: { groups: Group[]; onClose: () => void }) {
  const profiles = useProfiles();
  const list = profiles.data ?? [];
  const first = groups[0];
  const startOwn = groups.length === 1 && first?.own_limits != null;
  const [own, setOwn] = useState(startOwn);
  const [profileId, setProfileId] = useState(first?.profile_id ?? "");
  const [limits, setLimits] = useState<Limits | null>(first?.own_limits ?? null);
  const [problem, setProblem] = useState<string | null>(null);

  const chosen = profileId || list.find((p) => p.is_default)?.id || "";
  const shown = limits ?? list.find((p) => p.id === chosen)?.limits ?? DEFAULT_LIMITS;

  const apply = useAction(
    async () => {
      setProblem(null);
      const ids = groups.map((group) => group.id);
      try {
        await api.post(
          "/groups/config",
          own ? { group_ids: ids, limits: shown } : { group_ids: ids, profile_id: chosen },
        );
        onClose();
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không đổi được cấu hình");
      }
    },
    ["groups", "profiles"],
  );

  return (
    <Dialog title="Cấu hình nhóm" onClose={onClose}>
      <p>Cấu hình cho {groups.length} nhóm đã chọn.</p>
      <label className="inline">
        <input type="radio" name="config-mode" checked={!own} onChange={() => setOwn(false)} /> Dùng
        bộ cấu hình
      </label>
      <label className="inline">
        <input type="radio" name="config-mode" checked={own} onChange={() => setOwn(true)} /> Tự
        đặt riêng
      </label>
      {own ? (
        <LimitsFields value={shown} onChange={setLimits} />
      ) : (
        <div className="field">
          <label htmlFor="config-profile">Chọn bộ cấu hình</label>
          <select
            id="config-profile"
            value={chosen}
            onChange={(event) => setProfileId(event.target.value)}
          >
            {list.map((profile) => (
              <option key={profile.id} value={profile.id}>
                {profile.name}
              </option>
            ))}
          </select>
        </div>
      )}
      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      <div className="actions">
        <button type="button" onClick={onClose}>
          Hủy
        </button>
        <button
          type="button"
          className="primary"
          disabled={(!own && chosen === "") || apply.isPending}
          onClick={() => apply.mutate(undefined)}
        >
          Áp dụng
        </button>
      </div>
    </Dialog>
  );
}
