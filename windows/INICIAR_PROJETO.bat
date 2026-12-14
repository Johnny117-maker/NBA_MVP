@echo off
setlocal EnableExtensions
set "PYTHONUTF8=1"
cd /d "%~dp0.."
title NBA Analytics Lab - Iniciar projeto

echo ============================================================
echo  NBA Analytics Lab - Inicializacao
echo ============================================================
echo.

set "VENV_PY=%~dp0..\.venv\Scripts\python.exe"

if not exist "%~dp0..\app.py" (
    echo [ERRO] O app.py nao foi encontrado. Execute este BAT na pasta completa do projeto.
    goto :fail
)

if not exist "%~dp0..\scripts\prepare_start.ps1" (
    echo [ERRO] O auxiliar scripts\prepare_start.ps1 nao foi encontrado.
    echo Atualize os arquivos do projeto antes de iniciar.
    goto :fail
)

if not exist "%VENV_PY%" goto :install_dependencies

"%VENV_PY%" -c "import fastapi, uvicorn; import streamlit as st; import xgboost as xgb; from packaging.version import Version; assert Version('1.66') <= Version(st.__version__) < Version('2'); assert Version('3') <= Version(xgb.__version__) < Version('4')" >nul 2>&1
if errorlevel 1 goto :install_dependencies

goto :prepare_server

:install_dependencies
echo O ambiente virtual ou as dependencias atuais nao foram encontrados.
echo Vou instalar as dependencias antes de iniciar.
echo.
set "NBA_CALLED_FROM_START=1"
call "%~dp0INSTALAR_DEPENDENCIAS.bat"
if errorlevel 1 goto :fail

if not exist "%VENV_PY%" (
    echo [ERRO] O ambiente virtual nao foi criado.
    goto :fail
)

:prepare_server
if /i "%~1"=="--verificar" goto :verify_start

rem API (porta 8000) e site Next.js (porta 3000), cada um na sua janela. Pula o que ja estiver rodando.
netstat -ano | findstr /r /c:":8000 .*LISTENING" >nul
if errorlevel 1 (
    echo Iniciando a API em http://localhost:8000 ...
    start "NBA Analytics Lab - API" /d "%CD%" "%VENV_PY%" -m uvicorn api.main:app --port 8000
) else echo A API ja esta rodando na porta 8000.

netstat -ano | findstr /r /c:":3000 .*LISTENING" >nul
if errorlevel 1 (
    if exist "%CD%\web\node_modules" (
        echo Iniciando o site em http://localhost:3000 ...
        start "NBA Analytics Lab - Site" /d "%CD%\web" cmd /k npm run dev -- -H localhost
    ) else echo [AVISO] web\node_modules nao existe: rode "npm install" na pasta web para abrir o site.
) else echo O site ja esta rodando na porta 3000.
echo.

rem Padrao: abre o site. O Streamlit antigo so com "INICIAR_PROJETO.bat --streamlit".
if /i not "%~1"=="--streamlit" goto :open_web

powershell.exe -NoLogo -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0..\scripts\prepare_start.ps1" -ProjectRoot "%CD%" -Port 8501
if errorlevel 1 goto :fail

:run_app
echo Iniciando o Streamlit...
echo Endereco do projeto: http://localhost:8501
echo O navegador sera aberto automaticamente quando o servidor estiver pronto.
echo Os modelos atuais sao carregados pelo aplicativo; nao e preciso retreinar para abrir.
echo Para encerrar a aplicacao, pressione Ctrl+C nesta janela.
echo.
"%VENV_PY%" -m streamlit run "%~dp0..\app.py" --server.port 8501 --server.headless false --server.showEmailPrompt false --browser.serverAddress localhost
set "APP_EXIT_CODE=%ERRORLEVEL%"

if not "%APP_EXIT_CODE%"=="0" (
    echo.
    echo [AVISO] O Streamlit encerrou com codigo %APP_EXIT_CODE%.
    echo Se houve erro de dependencia, execute INSTALAR_DEPENDENCIAS.bat.
    echo Se outro programa ocupar a porta 8501, libere essa porta e tente novamente.
    echo Depois de atualizar arquivos Python, reinicie o servidor para recarregar os modulos.
    pause
)
exit /b %APP_EXIT_CODE%

:open_web
echo Aguardando o site ficar pronto (a primeira abertura pode levar ate 1 minuto)...
powershell.exe -NoLogo -NoProfile -Command "$end=(Get-Date).AddSeconds(120); while((Get-Date) -lt $end){ if(Get-NetTCPConnection -State Listen -LocalPort 3000 -ErrorAction SilentlyContinue){ exit 0 }; Start-Sleep -Seconds 1 }; exit 1"
if errorlevel 1 (
    echo [AVISO] O site nao respondeu na porta 3000. Confira a janela "NBA Analytics Lab - Site".
    pause
    exit /b 1
)
echo Abrindo http://localhost:3000 no navegador.
echo A API e o site ficam abertos nas proprias janelas; feche-as para encerrar.
start "" http://localhost:3000
exit /b 0

:verify_start
powershell.exe -NoLogo -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0..\scripts\prepare_start.ps1" -ProjectRoot "%CD%" -Port 8501 -CheckOnly
exit /b %ERRORLEVEL%

:fail
echo.
echo [ERRO] Nao foi possivel iniciar o projeto.
echo Confira a mensagem acima. Se faltar algum pacote, execute INSTALAR_DEPENDENCIAS.bat.
pause
exit /b 1
