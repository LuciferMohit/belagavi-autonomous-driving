@echo off
rem Belagavi city RL training: fast simulator pre-training, then live Unreal fine-tuning.
rem Usage: run_city_training.bat <python.exe> [sim_steps] [live_steps]
setlocal
cd /d "%~dp0"
set "PY=%~1"
if "%PY%"=="" set "PY=python"
set "SIM_STEPS=%~2"
if "%SIM_STEPS%"=="" set "SIM_STEPS=300000"
set "LIVE_STEPS=%~3"
if "%LIVE_STEPS%"=="" set "LIVE_STEPS=60000"
if not exist checkpoints mkdir checkpoints
title Belagavi RL - stage 1/2 simulator pre-training
echo === Stage 1/2: simulator pre-training (%SIM_STEPS% steps) ===
powershell -NoProfile -Command "& '%PY%' -u train.py sim %SIM_STEPS% 2>&1 | Tee-Object -FilePath checkpoints\sim_city_stdout.log"
if not exist checkpoints\best_sim_city_model.pt (
  echo Simulator stage produced no checkpoint - stopping.
  pause
  exit /b 1
)
title Belagavi RL - stage 2/2 live Unreal training (waiting for Play)
echo.
echo === Stage 2/2: live Unreal training (%LIVE_STEPS% steps), warm start from best_sim_city_model.pt ===
echo In Unreal: run  import importlib, init_unreal; importlib.reload(init_unreal)  then press Play.
powershell -NoProfile -Command "& '%PY%' -u train.py socket %LIVE_STEPS% checkpoints\best_sim_city_model.pt 2>&1 | Tee-Object -FilePath checkpoints\live_city_stdout.log"
echo Training finished.
pause
