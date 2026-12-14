import { memo, useState } from "react";
import { Link } from "react-router-dom";
import { Dialog } from "../components/Dialog";
import { QueryFeedback } from "../components/QueryFeedback";
import { PageHeader } from "../components/PageHeader";
import { type Project, useProjects, useCreateProject } from "../api/work";
import { projectStatusLabels } from "../lib/projectStatus";
import { formatCalendarDate } from "../lib/date";

const statusColors: Record<keyof typeof projectStatusLabels, string> = {
  active: "bg-green-900/50 text-green-400 border-green-800",
  on_hold: "bg-yellow-900/50 text-yellow-400 border-yellow-800",
  completed: "bg-blue-900/50 text-blue-400 border-blue-800",
  cancelled: "bg-gray-700 text-gray-400 border-gray-600",
};

export function Projects() {
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");

  const query = useProjects();
  const projects = query.data?.filter(
    (project) => statusFilter === "all" || project.status === statusFilter,
  );
  const createProject = useCreateProject();

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    if (createProject.isPending || !name.trim()) return;
    createProject.mutate(
      {
        name: name.trim(),
        description: description.trim() || undefined,
      },
      {
        onSuccess: () => {
          setName("");
          setDescription("");
          setStatusFilter("all");
          setShowCreate(false);
        },
      },
    );
  };

  return (
    <div className="page-workspace">
      <PageHeader
        title="Projekty"
        actions={
          <button
            onClick={() => {
              createProject.reset();
              setShowCreate(true);
            }}
            className="btn-primary"
          >
            + Nowy projekt
          </button>
        }
      />

      {/* Filters */}
      <div className="flex flex-wrap gap-2 mb-6">
        {(["all", "active", "on_hold", "completed", "cancelled"] as const).map(
          (s) => (
            <button
              key={s}
              aria-pressed={statusFilter === s}
              onClick={() => setStatusFilter(s)}
              className={`min-h-11 px-3 py-1.5 text-sm rounded-lg transition-colors ${
                statusFilter === s
                  ? "bg-gray-800 text-white"
                  : "text-gray-400 hover:text-gray-200"
              }`}
            >
              {s === "all" ? "Wszystkie" : projectStatusLabels[s]}
            </button>
          ),
        )}
      </div>

      {/* Create modal */}
      {showCreate && (
        <Dialog
          label="Nowy projekt"
          onClose={() => setShowCreate(false)}
          busy={createProject.isPending}
        >
          <h2 className="text-lg font-semibold text-white mb-4">
            Nowy projekt
          </h2>
          <form onSubmit={handleCreate} className="space-y-4">
            <div>
              <label
                htmlFor="project-name"
                className="block text-sm text-gray-400 mb-1"
              >
                Nazwa
              </label>
              <input
                id="project-name"
                maxLength={200}
                readOnly={createProject.isPending}
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="input"
                required
                autoFocus
              />
            </div>
            <div>
              <label
                htmlFor="project-description"
                className="block text-sm text-gray-400 mb-1"
              >
                Opis
              </label>
              <textarea
                id="project-description"
                readOnly={createProject.isPending}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="input"
                rows={3}
              />
            </div>
            <div className="flex gap-3 justify-end">
              <button
                type="button"
                disabled={createProject.isPending}
                onClick={() => setShowCreate(false)}
                className="btn-secondary"
              >
                Anuluj
              </button>
              <button
                type="submit"
                disabled={createProject.isPending || !name.trim()}
                className="btn-primary"
              >
                {createProject.isPending ? "Tworzenie..." : "Utwórz"}
              </button>
            </div>
            {createProject.isError && (
              <p role="alert" className="mt-3 text-sm text-red-300">
                Nie udało się utworzyć projektu. Dane pozostały w formularzu.
              </p>
            )}
          </form>
        </Dialog>
      )}

      {/* Projects grid */}
      <QueryFeedback
        loading={query.isLoading}
        error={query.isError}
        errorMessage="Nie udało się pobrać projektów."
        onRetry={query.refetch}
      >
        {projects?.length === 0 ? (
          <div className="card text-center py-12">
            {statusFilter === "all" ? (
              <p className="text-gray-500">Brak projektów</p>
            ) : (
              <>
                <p>Brak projektów z tym statusem.</p>
                <button
                  type="button"
                  className="btn-secondary mt-3"
                  onClick={() => setStatusFilter("all")}
                >
                  Pokaż wszystkie projekty
                </button>
              </>
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {projects?.map((project) => (
              <ProjectCard key={project.id} project={project} />
            ))}
          </div>
        )}
      </QueryFeedback>
    </div>
  );
}

const ProjectCard = memo(function ProjectCard({
  project,
}: {
  project: Project;
}) {
  return (
    <Link
      to={`/projects/${project.id}`}
      className="card hover:border-gray-700 transition-colors block"
    >
      <div className="flex items-start justify-between gap-2 mb-3">
        <h3 className="text-white font-medium [overflow-wrap:anywhere]">
          {project.name}
        </h3>
        <span
          className={`shrink-0 text-xs px-2 py-0.5 rounded-sm border ${statusColors[project.status]}`}
        >
          {projectStatusLabels[project.status]}
        </span>
      </div>
      {project.description && (
        <p className="text-sm text-gray-400 line-clamp-2 mb-3 [overflow-wrap:anywhere]">
          {project.description}
        </p>
      )}
      {project.deadline && (
        <p className="text-xs text-gray-500">
          Termin: {formatCalendarDate(project.deadline)}
        </p>
      )}
    </Link>
  );
});
