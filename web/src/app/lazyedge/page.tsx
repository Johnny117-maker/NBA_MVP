import { ExternalSourcePage } from "@/components/external-source";

export default function LazyEdgePage() {
  return (
    <ExternalSourcePage
      source="lazyedge"
      title="Palpites do LazyEdge"
      description="O LazyEdge dá um lado para todos os props de pontos, rebotes e assistências na linha principal, ao preço dos mercados de previsão (Kalshi e Polymarket). Esta tela só lê: nada daqui muda os nossos palpites."
      picksNote="Props de pontos, rebotes e assistências de todos os jogos desde 16/11, dos arquivos que o LazyEdge fecha minutos antes de cada jogo: a linha principal, no lado que ele acha mais provável, ao preço médio do mercado, sem taxa. Hoje aparece só o jogo grátis; os outros entram no dia seguinte. O resultado é do nosso box score. De 21/10 a 15/11 só existe o total por noite."
    >
      <p className="text-xs text-muted-foreground">
        O lucro em unidades parece grande porque são centenas de palpites por dia; compare pelo retorno. O retorno com a taxa desconta a menor das taxas dos dois mercados: 5% × (1 − preço) do valor apostado. Os dois estão bloqueados no Brasil desde abril de 2026, então esses preços servem para comparar, não para apostar daqui. A temporada é baixada aos poucos, até 25 dias por abertura.
      </p>
    </ExternalSourcePage>
  );
}
