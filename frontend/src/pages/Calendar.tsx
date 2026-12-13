import { useState, useMemo } from "react";
import { QueryFeedback } from "../components/QueryFeedback";
import { PageHeader } from "../components/PageHeader";
import { IconButton } from "../components/IconButton";
import {
  formatLocalTime,
  localDateIso,
  localDayRange,
  useLocalNow,
} from "../lib/date";
import { useTimeBlocks, useTasks, TimeBlock, Task } from "../api/work";

type ViewMode = "week" | "month";

function getMonday(d: Date) {
  const date = new Date(d);
  const day = date.getDay();
  const diff = date.getDate() - day + (day === 0 ? -6 : 1);
  date.setDate(diff);
  return date;
}

function getFirstOfMonth(d: Date) {
  return new Date(d.getFullYear(), d.getMonth(), 1);
}

function addDays(d: Date, n: number) {
  const date = new Date(d);
  date.setDate(date.getDate() + n);
  return date;
}

function addMonths(d: Date, n: number) {
  const last = new Date(d.getFullYear(), d.getMonth() + n + 1, 0);
  return new Date(
    last.getFullYear(),
    last.getMonth(),
    Math.min(d.getDate(), last.getDate()),
  );
}

function formatDate(d: Date) {
  return localDateIso(d);
}

function sameDay(a: Date, b: Date) {
  return a.toDateString() === b.toDateString();
}

const dayNames = ["Pn", "Wt", "Śr", "Cz", "Pt", "So", "Nd"];
const monthNames = [
  "Styczeń",
  "Luty",
  "Marzec",
  "Kwiecień",
  "Maj",
  "Czerwiec",
  "Lipiec",
  "Sierpień",
  "Wrzesień",
  "Październik",
  "Listopad",
  "Grudzień",
];

const blockColors: Record<string, string> = {
  deep_work: "bg-blue-500/20 text-blue-300 border-blue-500/30",
  meeting: "bg-purple-500/20 text-purple-300 border-purple-500/30",
  shallow: "bg-cyan-500/20 text-cyan-300 border-cyan-500/30",
  break: "bg-gray-500/20 text-gray-400 border-gray-500/30",
};

const taskPriorityColors: Record<string, string> = {
  urgent: "border-red-500 text-red-300",
  high: "border-orange-500 text-orange-300",
  medium: "border-yellow-500 text-yellow-300",
  low: "border-green-500 text-green-300",
};

function formatTime(iso: string) {
  return formatLocalTime(iso);
}

export function Calendar() {
  const [viewMode, setViewMode] = useState<ViewMode>("week");
  const [anchor, setAnchor] = useState(() => new Date());
  const weekStart = useMemo(() => getMonday(anchor), [anchor]);

  const now = useLocalNow();
  const isCurrentWeek = sameDay(getMonday(now), weekStart);
  const isCurrentMonth =
    now.getMonth() === anchor.getMonth() &&
    now.getFullYear() === anchor.getFullYear();

  // Compute visible range
  const range = useMemo(() => {
    if (viewMode === "week") {
      const days = Array.from({ length: 7 }, (_, i) => addDays(weekStart, i));
      return { days, start: formatDate(days[0]), end: formatDate(days[6]) };
    } else {
      const first = getFirstOfMonth(anchor);
      const startPad = (first.getDay() + 6) % 7; // Monday = 0
      const totalDays = 42;
      const days = Array.from({ length: totalDays }, (_, i) =>
        addDays(first, i - startPad),
      );
      return {
        days,
        start: formatDate(days[0]),
        end: formatDate(days[totalDays - 1]),
      };
    }
  }, [viewMode, weekStart, anchor]);

  // Fetch data for visible range
  const blocksQuery = useTimeBlocks({
    start_time: localDayRange(range.days[0]).start_time,
    end_time: localDayRange(range.days[range.days.length - 1]).end_time,
  });
  const tasksQuery = useTasks({ limit: 500 });
  const blocks = blocksQuery.data;
  const tasks = tasksQuery.data;

  // Index by day
  const blocksByDay = useMemo(() => {
    const map = new Map<string, TimeBlock[]>();
    if (!blocks) return map;
    for (const day of range.days) {
      const bounds = localDayRange(day);
      const matching = blocks.filter(
        (block) =>
          new Date(block.end_time) > new Date(bounds.start_time) &&
          new Date(block.start_time) < new Date(bounds.end_time),
      );
      map.set(formatDate(day), matching);
    }
    return map;
  }, [blocks, range.days]);

  const tasksByDay = useMemo(() => {
    const map = new Map<string, Task[]>();
    if (!tasks) return map;
    for (const t of tasks) {
      if (!t.due_date) continue;
      const list = map.get(t.due_date) || [];
      list.push(t);
      map.set(t.due_date, list);
    }
    return map;
  }, [tasks]);

  // Navigation
  const move = (step: number) => {
    setAnchor((day) =>
      viewMode === "week" ? addDays(day, 7 * step) : addMonths(day, step),
    );
  };
  const today = () => setAnchor(now);

  const headerLabel =
    viewMode === "week"
      ? `${range.days[0].toLocaleDateString("pl-PL")} – ${range.days[6].toLocaleDateString("pl-PL")}`
      : `${monthNames[anchor.getMonth()]} ${anchor.getFullYear()}`;

  return (
    <div className="page-workspace">
      <PageHeader
        title="Kalendarz"
        description={headerLabel}
        actions={
          <>
            {/* View toggle */}
            <div className="flex bg-gray-800 rounded-lg p-0.5 mr-2">
              {(["week", "month"] as ViewMode[]).map((m) => (
                <button
                  key={m}
                  aria-pressed={viewMode === m}
                  onClick={() => setViewMode(m)}
                  className={`min-h-11 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                    viewMode === m
                      ? "bg-advisor-700 text-white"
                      : "text-gray-400 hover:text-gray-200"
                  }`}
                >
                  {m === "week" ? "Tydzień" : "Miesiąc"}
                </button>
              ))}
            </div>
            <IconButton
              icon="previous"
              label={
                viewMode === "week" ? "Poprzedni tydzień" : "Poprzedni miesiąc"
              }
              onClick={() => move(-1)}
            />
            <button
              onClick={today}
              className={`min-h-11 text-sm px-3 py-1.5 rounded-lg ${
                (viewMode === "week" && isCurrentWeek) ||
                (viewMode === "month" && isCurrentMonth)
                  ? "calendar-current-jump"
                  : "text-gray-400 hover:text-gray-200"
              }`}
            >
              Dzisiaj
            </button>
            <IconButton
              icon="next"
              label={
                viewMode === "week" ? "Następny tydzień" : "Następny miesiąc"
              }
              onClick={() => move(1)}
            />
          </>
        }
      />

      <QueryFeedback
        loading={blocksQuery.isLoading || tasksQuery.isLoading}
        error={blocksQuery.isError || tasksQuery.isError}
        errorMessage="Nie udało się pobrać kalendarza."
        onRetry={() => {
          void blocksQuery.refetch();
          void tasksQuery.refetch();
        }}
      >
        <div className="space-y-3 lg:hidden" role="region" aria-label="Agenda">
          {range.days
            .filter(
              (day) =>
                viewMode === "week" || day.getMonth() === anchor.getMonth(),
            )
            .map((day) => (
              <DayCell
                key={formatDate(day)}
                day={day}
                isToday={sameDay(now, day)}
                blocks={blocksByDay.get(formatDate(day)) ?? []}
                tasks={tasksByDay.get(formatDate(day)) ?? []}
                compact={false}
                agenda
              />
            ))}
        </div>
        {/* Week view */}
        {viewMode === "week" && (
          <div className="hidden lg:grid grid-cols-7 gap-3">
            {range.days.map((day, i) => {
              const key = formatDate(day);
              const dayBlocks = blocksByDay.get(key) || [];
              const dayTasks = tasksByDay.get(key) || [];
              const isToday = sameDay(now, day);

              return (
                <DayCell
                  key={key}
                  day={day}
                  dayName={dayNames[i]}
                  isToday={isToday}
                  blocks={dayBlocks}
                  tasks={dayTasks}
                  compact={false}
                />
              );
            })}
          </div>
        )}

        {/* Month view */}
        {viewMode === "month" && (
          <div className="hidden lg:block">
            <div className="grid grid-cols-7 mb-1">
              {dayNames.map((n) => (
                <div
                  key={n}
                  className="text-center text-xs font-medium text-gray-500 py-1"
                >
                  {n}
                </div>
              ))}
            </div>
            <div className="grid grid-cols-7 gap-px bg-gray-800 rounded-lg overflow-hidden">
              {range.days.map((day) => {
                const key = formatDate(day);
                const dayBlocks = blocksByDay.get(key) || [];
                const dayTasks = tasksByDay.get(key) || [];
                const isToday = sameDay(now, day);
                const isOtherMonth = day.getMonth() !== anchor.getMonth();

                return (
                  <DayCell
                    key={key}
                    day={day}
                    isToday={isToday}
                    blocks={dayBlocks}
                    tasks={dayTasks}
                    compact={true}
                    dimmed={isOtherMonth}
                  />
                );
              })}
            </div>
          </div>
        )}
      </QueryFeedback>
    </div>
  );
}

function DayCell({
  day,
  dayName,
  isToday,
  blocks,
  tasks,
  compact,
  dimmed,
  agenda = false,
}: {
  day: Date;
  dayName?: string;
  isToday: boolean;
  blocks: TimeBlock[];
  tasks: Task[];
  compact: boolean;
  dimmed?: boolean;
  agenda?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const limit = compact ? 2 : 10;
  const hiddenCount =
    Math.max(0, blocks.length - limit) + Math.max(0, tasks.length - limit);
  const end = agenda || expanded ? undefined : limit;
  return (
    <div
      aria-current={isToday ? "date" : undefined}
      className={`calendar-day min-w-0 ${compact ? "bg-gray-900 min-h-[90px] p-1.5" : agenda ? "rounded-lg border border-gray-800 bg-gray-900 px-4 py-3" : "card min-h-[200px]"}`}
    >
      <div
        className={`${compact ? "text-center" : agenda ? "mb-1 text-left" : "text-center mb-3"}`}
      >
        {dayName && <p className="text-xs text-gray-500">{dayName}</p>}
        <p
          className={`${compact ? "text-xs font-medium mt-0.5" : agenda ? "text-base font-semibold" : "text-lg font-bold"} ${
            isToday
              ? "calendar-current-label"
              : dimmed
                ? "text-gray-600"
                : "text-white"
          }`}
        >
          {agenda
            ? day.toLocaleDateString("pl-PL", {
                weekday: "long",
                day: "numeric",
                month: "long",
              })
            : day.getDate()}
        </p>
      </div>

      <div className={`${compact ? "space-y-0.5" : "space-y-1.5"}`}>
        {agenda && blocks.length === 0 && tasks.length === 0 && (
          <p className="text-sm text-gray-400">Brak zaplanowanych pozycji.</p>
        )}
        {/* Time blocks */}
        {blocks.slice(0, end).map((b) => (
          <div
            key={b.id}
            className={`px-1.5 py-0.5 rounded-sm text-sm border-l-2 ${blockColors[b.block_type] || blockColors.shallow}`}
          >
            {compact && !expanded ? (
              <span className="truncate block">
                {b.title || formatTime(b.start_time)}
              </span>
            ) : (
              <>
                <p className="font-medium break-words">{b.title}</p>
                <p>
                  {formatTime(b.start_time)} – {formatTime(b.end_time)}
                </p>
              </>
            )}
          </div>
        ))}

        {/* Tasks with due dates */}
        {tasks.slice(0, end).map((t) => (
          <div
            key={t.id}
            className={`px-1.5 py-0.5 rounded-sm text-sm border-l-2 ${
              t.status === "done"
                ? "border-gray-500 text-gray-500 line-through"
                : taskPriorityColors[t.priority] || taskPriorityColors.medium
            }`}
          >
            {compact && !expanded ? (
              <span className="truncate block">{t.title}</span>
            ) : (
              <p className="font-medium break-words">{t.title}</p>
            )}
          </div>
        ))}

        {!agenda && hiddenCount > 0 && (
          <button
            type="button"
            aria-expanded={expanded}
            aria-label={`${expanded ? "Zwiń" : "Pokaż więcej"} — ${day.toLocaleDateString("pl-PL")}`}
            onClick={() => setExpanded((value) => !value)}
            className="min-h-11 text-sm text-advisor-300 underline"
          >
            {expanded ? "Zwiń" : `+${hiddenCount} więcej`}
          </button>
        )}
      </div>
    </div>
  );
}
