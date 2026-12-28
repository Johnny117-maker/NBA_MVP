import { ExternalSourcePage } from "@/components/external-source";

export default function LazyEdgePage() {
  return (
    <ExternalSourcePage
      source="lazyedge"
      title="Palpites do LazyEdge"
      description="O LazyEdge dá um lado para todos os props de pontos, rebotes e assistências na linha principal, ao preço dos mercados de previsão (Kalshi e Polymarket). Esta tela só lê: nada daqui muda os nossos palpites."
      picksNote="Antes do jogo, o LazyEdge só abre de graça os props de um jogo por dia. Os dos outros jogos ele publica em arquivo depois do início (página Sealed predictions), que esta tela ainda não lê; aqui eles entram só no total da noite. Os do jogo grátis ficam guardados aqui a partir de 27/12, com o último preço visto antes do jogo e o resultado do nosso box score."
    >
      <p className="text-xs text-muted-foreground">
        O lucro em unidades parece grande porque são centenas de palpites por dia; compare pelo retorno. O retorno com a taxa desconta a menor das taxas dos dois mercados: 5% × (1 − preço) do valor apostado. Os dois estão bloqueados no Brasil desde abril de 2026, então esses preços servem para comparar, não para apostar daqui. A temporada é baixada aos poucos, até 25 dias por abertura.
      </p>
    </ExternalSourcePage>
  );
}
