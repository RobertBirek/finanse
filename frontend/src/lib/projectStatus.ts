import type { Project } from "../api/work";

export const projectStatusLabels: Record<Project["status"], string> = {
  active: "Aktywny",
  on_hold: "Wstrzymany",
  completed: "Zakończony",
  cancelled: "Anulowany",
};
