import type { Grade } from "@/lib/api";
import { cn } from "@/lib/utils";

export const GRADE_STYLE: Record<Grade, { text: string; dot: string; ring: string; short: string }> = {
  "Excelente oportunidade": { text: "text-grade-excellent", dot: "bg-grade-excellent", ring: "border-grade-excellent/50", short: "Excelente" },
  "Boa oportunidade": { text: "text-grade-good", dot: "bg-grade-good", ring: "border-grade-good/50", short: "Boa" },
  "Oportunidade moderada": { text: "text-grade-moderate", dot: "bg-grade-moderate", ring: "border-grade-moderate/40", short: "Moderada" },
  "Sem vantagem estatística": { text: "text-grade-none", dot: "bg-grade-none", ring: "border-border", short: "Sem vantagem" },
  "Evitar aposta": { text: "text-grade-avoid", dot: "bg-grade-avoid", ring: "border-grade-avoid/40", short: "Evitar" },
};

export const GRADE_ORDER: Grade[] = [
  "Excelente oportunidade",
  "Boa oportunidade",
  "Oportunidade moderada",
  "Sem vantagem estatística",
  "Evitar aposta",
];

export function GradeBadge({ grade, className }: { grade: Grade; className?: string }) {
  const style = GRADE_STYLE[grade];
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-xs font-semibold", style.text, className)}>
      <span className={cn("size-2 rounded-full", style.dot)} aria-hidden />
      {grade}
    </span>
  );
}

export function ConfidenceBadge({ level }: { level: "Alta" | "Média" | "Baixa" }) {
  const filled = level === "Alta" ? 3 : level === "Média" ? 2 : 1;
  return (
    <span
      className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
      title="Confiança estatística: tamanho da amostra, variância e qualidade dos dados. Não é probabilidade de acerto."
    >
      <span className="flex gap-0.5" aria-hidden>
        {[1, 2, 3].map((i) => (
          <span key={i} className={cn("h-2.5 w-1 rounded-sm", i <= filled ? "bg-foreground/80" : "bg-foreground/15")} />
        ))}
      </span>
      Confiança {level.toLowerCase()}
    </span>
  );
}
