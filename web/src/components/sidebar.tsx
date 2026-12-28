"use client";

import {
  Activity,
  BarChart3,
  Brain,
  CalendarDays,
  Crosshair,
  FlaskConical,
  Gauge,
  Layers,
  LayoutDashboard,
  ListOrdered,
  Menu,
  NotebookPen,
  Scale,
  Search,
  Shield,
  Swords,
  Target,
  TrendingUp,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { useParlay } from "@/lib/parlay-store";
import { cn } from "@/lib/utils";

export const NAV = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/jogos", label: "Jogos do Dia", icon: CalendarDays },
  { href: "/betting", label: "Betting Intelligence", icon: Target },
  { href: "/props", label: "Player Props", icon: Activity },
  { href: "/painel", label: "Painel Props", icon: ListOrdered },
  { href: "/analise", label: "Game Analysis", icon: Swords },
  { href: "/multiplas", label: "Parlay Builder", icon: Layers },
  { href: "/jogadores", label: "Player Explorer", icon: Search },
  { href: "/times", label: "Team Analytics", icon: Shield },
  { href: "/modelos", label: "Model Performance", icon: Gauge },
  { href: "/erros", label: "Error Intelligence", icon: Brain },
  { href: "/tracker", label: "Bet Tracker", icon: NotebookPen },
  { href: "/comparativo", label: "Comparativo", icon: Scale },
  { href: "/lazyedge", label: "LazyEdge", icon: TrendingUp },
  { href: "/lazyedge-betting", label: "LazyEdge Intelligence", icon: Crosshair },
  { href: "/proplab", label: "PropLab", icon: FlaskConical },
] as const;

function NavLinks({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const { ids } = useParlay();
  return (
    <nav className="space-y-0.5" aria-label="Navegação principal">
      {NAV.map(({ href, label, icon: Icon }) => {
        const active = pathname === href;
        return (
          <Link
            key={href}
            href={href}
            onClick={onNavigate}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
              active
                ? "bg-sidebar-accent font-medium text-sidebar-accent-foreground"
                : "text-sidebar-foreground/70 hover:bg-sidebar-accent/60 hover:text-sidebar-foreground",
            )}
          >
            <Icon className={cn("size-4", active && "text-sidebar-primary")} aria-hidden />
            <span className="flex-1">{label}</span>
            {href === "/multiplas" && ids.length > 0 && (
              <span className="tabular rounded-full bg-sidebar-primary px-1.5 text-[10px] font-semibold text-sidebar-primary-foreground">
                {ids.length}
              </span>
            )}
          </Link>
        );
      })}
    </nav>
  );
}

function Brand() {
  return (
    <Link href="/" className="flex items-center gap-2.5 px-3">
      <span className="grid size-8 place-items-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
        <BarChart3 className="size-4" aria-hidden />
      </span>
      <span className="leading-tight">
        <span className="block text-sm font-semibold">NBA Analytics Lab</span>
        <span className="block text-[11px] text-sidebar-foreground/60">Betting Intelligence</span>
      </span>
    </Link>
  );
}

export function Sidebar() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col gap-6 border-r border-sidebar-border bg-sidebar py-5 lg:flex">
        <Brand />
        <div className="flex-1 overflow-y-auto px-2">
          <NavLinks />
        </div>
        <p className="px-5 text-[11px] leading-snug text-sidebar-foreground/50">
          Estimativas experimentais. Não é recomendação de aposta.
        </p>
      </aside>
      <div className="sticky top-0 z-30 flex items-center justify-between border-b border-sidebar-border bg-sidebar/95 px-3 py-2.5 backdrop-blur lg:hidden">
        <Brand />
        <button onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-label="Abrir menu" className="rounded-md p-2 hover:bg-sidebar-accent">
          {open ? <X className="size-5" /> : <Menu className="size-5" />}
        </button>
      </div>
      {open && (
        <div className="fixed inset-x-0 top-[53px] z-20 border-b border-sidebar-border bg-sidebar p-2 shadow-xl lg:hidden">
          <NavLinks onNavigate={() => setOpen(false)} />
        </div>
      )}
    </>
  );
}
