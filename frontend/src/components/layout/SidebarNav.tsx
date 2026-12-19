import React from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Activity,
  Building2,
  ChevronLeft,
  ChevronRight,
  MapPin,
  Search,
  X,
} from "lucide-react";

export type PlatformModule = "infrastructure" | "search" | "automation";

interface SidebarNavProps {
  activeModule: PlatformModule;
  onSelectModule: (module: PlatformModule) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  activeCorridorsCount: number;
  onOpenLocationsModal: () => void;
}

const NAV_ITEMS: Array<{
  id: PlatformModule;
  label: string;
  shortDesc: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  {
    id: "infrastructure",
    label: "Infrastructure Intelligence",
    shortDesc: "Corridors & Projects",
    icon: Building2,
  },
  {
    id: "search",
    label: "Search Intelligence",
    shortDesc: "Buyer Search Demand",
    icon: Search,
  },
  {
    id: "automation",
    label: "Automation Control Centre",
    shortDesc: "Schedule, Reports & SMTP",
    icon: Activity,
  },
];

export const SidebarNav: React.FC<SidebarNavProps> = ({
  activeModule,
  onSelectModule,
  collapsed,
  onToggleCollapse,
  mobileOpen,
  onCloseMobile,
  activeCorridorsCount,
  onOpenLocationsModal,
}) => {
  const renderNavBody = (isMobile: boolean) => {
    const showLabels = isMobile || !collapsed;

    return (
      <div className="flex h-full flex-col justify-between bg-white">
        {/* Top Brand + Collapse Control */}
        <div>
          <div
            className={`flex h-16 items-center border-b border-ss-border px-4 ${
              showLabels ? "justify-between" : "justify-center"
            }`}
          >
            <img
              src={import.meta.env.BASE_URL + (showLabels ? "stepsstone-logo.png" : "stepsstone-icon.png")}
              alt="StepsStone Intelligence Platform"
              className={showLabels ? "w-44 max-w-[80%] object-contain" : "h-10 w-10 object-contain"}
            />

            {isMobile ? (
              <button
                type="button"
                onClick={onCloseMobile}
                aria-label="Close navigation menu"
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-ss-ink"
              >
                <X className="h-4 w-4" />
              </button>
            ) : (
              showLabels && (
                <button
                  type="button"
                  onClick={onToggleCollapse}
                  aria-label="Collapse sidebar"
                  title="Collapse sidebar"
                  className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-ss-ink"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
              )
            )}
          </div>

          {!isMobile && !showLabels && (
            <div className="flex justify-center border-b border-ss-border py-2">
              <button
                type="button"
                onClick={onToggleCollapse}
                aria-label="Expand sidebar"
                title="Expand sidebar"
                className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-ss-ink"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          )}

          {/* Primary Module Links */}
          <nav aria-label="Primary modules" className="space-y-1 p-3">
            {showLabels && (
              <div className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Modules
              </div>
            )}
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeModule === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    onSelectModule(item.id);
                    if (isMobile) onCloseMobile();
                  }}
                  title={!showLabels ? item.label : undefined}
                  aria-current={isActive ? "page" : undefined}
                  className={`group flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left transition ${
                    isActive
                      ? "bg-ss-primary text-white shadow-sm"
                      : "text-ss-ink hover:bg-ss-primary-soft/60 hover:text-ss-primary"
                  } ${!showLabels ? "justify-center px-2" : ""}`}
                >
                  <Icon
                    className={`h-4 w-4 shrink-0 ${
                      isActive ? "text-ss-accent" : "text-slate-500 group-hover:text-ss-primary"
                    }`}
                  />
                  {showLabels && (
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-xs font-semibold leading-tight">
                        {item.label}
                      </div>
                      <div
                        className={`mt-0.5 truncate text-[10px] ${
                          isActive ? "text-emerald-100/80" : "text-slate-500"
                        }`}
                      >
                        {item.shortDesc}
                      </div>
                    </div>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Sidebar Footer: Quick Corridors Management */}
        <div className="border-t border-ss-border p-3">
          <button
            type="button"
            onClick={() => {
              onOpenLocationsModal();
              if (isMobile) onCloseMobile();
            }}
            title={!showLabels ? `Monitored Corridors (${activeCorridorsCount})` : undefined}
            className={`flex w-full items-center gap-2.5 rounded-xl border border-ss-border bg-[#F8FAFB] px-3 py-2.5 text-xs font-semibold text-ss-ink transition hover:border-ss-primary/40 hover:bg-ss-primary-soft/50 ${
              !showLabels ? "justify-center px-2" : ""
            }`}
          >
            <MapPin className="h-4 w-4 shrink-0 text-ss-primary" />
            {showLabels && (
              <div className="flex flex-1 items-center justify-between gap-2">
                <span className="truncate">Monitored Corridors</span>
                <span className="rounded-full bg-ss-primary-soft px-2 py-0.5 text-[11px] font-bold text-ss-primary">
                  {activeCorridorsCount}
                </span>
              </div>
            )}
          </button>
        </div>
      </div>
    );
  };

  return (
    <>
      {/* Desktop Sticky Collapsible Sidebar */}
      <aside
        className={`hidden shrink-0 border-r border-ss-border bg-white transition-[width] duration-200 lg:block ${
          collapsed ? "w-[74px]" : "w-64"
        }`}
      >
        <div className="sticky top-0 h-screen">{renderNavBody(false)}</div>
      </aside>

      {/* Mobile Slide-Over Navigation */}
      <AnimatePresence>
        {mobileOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={onCloseMobile}
              className="fixed inset-0 bg-[#172B3A]/40 backdrop-blur-[1px]"
            />
            <motion.aside
              initial={{ x: -272 }}
              animate={{ x: 0 }}
              exit={{ x: -272 }}
              transition={{ type: "spring", damping: 28, stiffness: 320 }}
              className="relative z-10 h-full w-64 border-r border-ss-border bg-white shadow-xl"
            >
              {renderNavBody(true)}
            </motion.aside>
          </div>
        )}
      </AnimatePresence>
    </>
  );
};
