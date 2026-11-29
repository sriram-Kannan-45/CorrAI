import { ChevronLeft, ChevronRight, Search } from "lucide-react";

interface TableToolbarProps {
  search: string;
  onSearchChange: (val: string) => void;
  placeholder: string;
  totalCount: number;
  filteredCount: number;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
}

export function TableToolbar({
  search,
  onSearchChange,
  placeholder,
  totalCount,
  filteredCount,
  page,
  pageSize,
  onPageChange,
}: TableToolbarProps) {
  const totalPages = Math.max(1, Math.ceil(filteredCount / pageSize));
  const safePage = Math.min(page, totalPages);
  const start = filteredCount === 0 ? 0 : (safePage - 1) * pageSize + 1;
  const end = Math.min(filteredCount, safePage * pageSize);

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b border-slate-200/80 dark:border-white/[0.06] bg-slate-50/60 dark:bg-white/[0.02]">
      <div className="relative w-full sm:w-72">
        <Search className="h-3.5 w-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
        <input
          type="text"
          value={search}
          onChange={(e) => {
            onSearchChange(e.target.value);
            onPageChange(1);
          }}
          placeholder={placeholder}
          className="w-full rounded-lg border border-slate-200 dark:border-white/[0.08] bg-white dark:bg-[#0d121f] pl-8 pr-3 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-brand-500"
        />
      </div>

      <div className="flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400 tabular-nums">
        <span>
          Showing {start}–{end} of {filteredCount}
          {filteredCount !== totalCount ? ` (${totalCount} total)` : ""}
        </span>
        {totalPages > 1 && (
          <div className="flex items-center gap-1">
            <button
              type="button"
              disabled={safePage <= 1}
              onClick={() => onPageChange(safePage - 1)}
              aria-label="Previous page"
              className="rounded-md border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-slate-900 p-1 disabled:opacity-40 hover:bg-slate-50 dark:hover:bg-slate-800"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <span className="px-1.5 font-medium">
              {safePage} / {totalPages}
            </span>
            <button
              type="button"
              disabled={safePage >= totalPages}
              onClick={() => onPageChange(safePage + 1)}
              aria-label="Next page"
              className="rounded-md border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-slate-900 p-1 disabled:opacity-40 hover:bg-slate-50 dark:hover:bg-slate-800"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
