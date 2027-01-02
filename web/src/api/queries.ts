import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Schemas } from "./client";

export type Session = Schemas["SessionOut"];
export type Group = Schemas["GroupOut"];
export type Profile = Schemas["ProfileOut"];
export type Run = Schemas["RunOut"];
export type Post = Schemas["PostOut"];
export type Queue = Schemas["QueueOut"];
export type Operation = Schemas["Operation"];
export type SystemInfo = Schemas["SystemOut"];
export type DiskInfo = Schemas["DiskOut"];
export type TaskInfo = Schemas["TaskOut"];
export type Report = Schemas["ReportOut"];
export type Overview = Schemas["OverviewOut"];
export type ReportOptions = Schemas["ReportOptionsOut"];
export interface ReportQuery {
  start: string;
  end: string;
  groupId: string;
  sessionId: string;
}

const POLL_MS = 2000;

export const useSetup = () =>
  useQuery({ queryKey: ["setup"], queryFn: () => api.get<Schemas["SetupOut"]>("/setup") });
export const useSessions = () =>
  useQuery({ queryKey: ["sessions"], queryFn: () => api.get<Session[]>("/sessions") });
export const useGroups = () =>
  useQuery({ queryKey: ["groups"], queryFn: () => api.get<Group[]>("/groups") });
export const useProfiles = () =>
  useQuery({ queryKey: ["profiles"], queryFn: () => api.get<Profile[]>("/profiles") });
export const useRuns = (limit: number) =>
  useQuery({
    queryKey: ["runs", limit],
    queryFn: () => api.get<Run[]>(`/runs?limit=${limit}`),
    placeholderData: keepPreviousData,
  });
export const useRun = (id: string) =>
  useQuery({ queryKey: ["run", id], queryFn: () => api.get<Run>(`/runs/${id}`) });
export const useRunPosts = (id: string) =>
  useQuery({ queryKey: ["run", id, "posts"], queryFn: () => api.get<Post[]>(`/runs/${id}/posts`) });
export const usePost = (id: string) =>
  useQuery({
    queryKey: ["post", id],
    queryFn: () => api.get<Schemas["PostDetailOut"]>(`/posts/${id}`),
  });
export const useQueue = () =>
  useQuery({
    queryKey: ["queue"],
    queryFn: () => api.get<Queue>("/queue"),
    refetchInterval: POLL_MS,
  });
export const useReport = ({ start, end, groupId, sessionId }: ReportQuery) =>
  useQuery({
    queryKey: ["report", start, end, groupId, sessionId],
    queryFn: () => {
      const query = new URLSearchParams({ start, end });
      if (groupId) query.set("group_id", groupId);
      if (sessionId) query.set("session_id", sessionId);
      return api.get<Report>(`/reports?${query}`);
    },
    placeholderData: keepPreviousData,
  });
export const useReportOptions = () =>
  useQuery({
    queryKey: ["report-options"],
    queryFn: () => api.get<ReportOptions>("/reports/options"),
  });
/** What needs doing and the week's figures: asked again every 10 seconds. */
export const useOverview = () =>
  useQuery({
    queryKey: ["overview"],
    queryFn: () => api.get<Overview>("/overview"),
    refetchInterval: 10_000,
  });
export const useSystem = () =>
  useQuery({ queryKey: ["system"], queryFn: () => api.get<SystemInfo>("/system") });
export const useDisk = () =>
  useQuery({ queryKey: ["disk"], queryFn: () => api.get<DiskInfo>("/system/disk") });
export const useTask = () =>
  useQuery({ queryKey: ["task"], queryFn: () => api.get<TaskInfo>("/system/task") });
export const useBrowsers = () =>
  useQuery({ queryKey: ["browsers"], queryFn: () => api.get<Schemas["BrowsersOut"]>("/browsers") });

/** A long operation: asked again every 2 seconds until it ends. */
export const useOperation = (id: string | null) =>
  useQuery({
    queryKey: ["operation", id],
    queryFn: () => api.get<Operation>(`/operations/${id}`),
    enabled: id !== null,
    refetchInterval: (query) => (query.state.data?.status === "RUNNING" ? POLL_MS : false),
  });

export function useInvalidate(): (...keys: string[]) => Promise<void> {
  const client = useQueryClient();
  return async (...keys) => {
    await Promise.all(keys.map((key) => client.invalidateQueries({ queryKey: [key] })));
  };
}

export function useAction<A, R = unknown>(
  run: (arg: A) => Promise<R>,
  invalidates: string[] = [],
) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: run,
    onSuccess: () => invalidate(...invalidates),
  });
}

export const startOperation = (path: string, body?: unknown) => api.post<Operation>(path, body);
export const cancelOperation = (id: string) => api.post<Operation>(`/operations/${id}/cancel`);
