# NBA Analytics Lab — web

Frontend Next.js da plataforma. Consome a API FastAPI do diretório raiz (`api/`).

```bash
npm ci
npm run dev        # http://localhost:3000; a API deve estar em NEXT_PUBLIC_API_URL (padrão http://localhost:8000)
npm run lint && npx tsc --noEmit && npm run build
```

- `src/lib/api.ts`: tipos das respostas e o hook `useApi`.
- `src/lib/format.ts`: números, porcentagens e horários em pt-BR (horário de Brasília).
- `src/components/`: card de oportunidade, gráficos (linha × projeção, histórico × linha), badges de classificação.
- `src/app/*`: uma pasta por página da barra lateral.

O tema escuro e as cores de classificação (`--grade-*`) ficam em `src/app/globals.css`.
