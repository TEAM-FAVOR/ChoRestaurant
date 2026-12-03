@echo off
setlocal enabledelayedexpansion
title Cho Restaurant - Unified Development Server (TEAM-FAVOR)
cd /d "%~dp0"

echo ============================================================================
echo   Cho Restaurant - Ordering ^& Delivery Management System
echo   Unified Team Server ^(Core, Accounts, Menu, Orders, Delivery, Dashboard^)
echo ============================================================================
echo.

if not defined DJANGO_SETTINGS_MODULE set "DJANGO_SETTINGS_MODULE=config.settings.dev"
if not defined USE_IN_MEMORY_CHANNEL_LAYER set "USE_IN_MEMORY_CHANNEL_LAYER=True"
if not defined CELERY_TASK_ALWAYS_EAGER set "CELERY_TASK_ALWAYS_EAGER=True"

if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Creating Python virtual environment ^(.venv^)...
    where py >nul 2>&1
    if !errorlevel! equ 0 (
        py -3.14 -m venv .venv 2>nul || py -3 -m venv .venv 2>nul || python -m venv .venv
    ) else (
        python -m venv .venv
    )
    if errorlevel 1 (
        echo ERROR: Could not create virtual environment. Make sure Python 3.11+ is installed.
        pause
        exit /b 1
    )
    echo Installing requirements...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo ERROR: Failed to install dependencies from requirements.txt.
        pause
        exit /b 1
    )
) else (
    echo [1/5] Virtual environment detected ^(.venv^).
    ".venv\Scripts\python.exe" -c "import django, rest_framework, channels, daphne, celery" >nul 2>&1
    if errorlevel 1 (
        echo Missing packages detected; installing requirements.txt...
        ".venv\Scripts\python.exe" -m pip install -r requirements.txt
        if errorlevel 1 (
            echo ERROR: Failed to install dependencies from requirements.txt.
            pause
            exit /b 1
        )
    )
)

echo.
echo [2/5] Running Django system checks...
".venv\Scripts\python.exe" manage.py check
if errorlevel 1 (
    echo ERROR: Django system checks failed.
    pause
    exit /b 1
)

echo.
echo [3/5] Applying database migrations ^(all apps^)...
".venv\Scripts\python.exe" manage.py migrate
if errorlevel 1 (
    echo ERROR: Database migrations failed.
    pause
    exit /b 1
)

echo.
echo [4/5] Seeding demo data ^(Roles, Profiles, Addresses, Menu^)...
".venv\Scripts\python.exe" manage.py seed_dev1_data
if errorlevel 1 (
    echo ERROR: Seeding demo data failed.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -c "import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.dev'); django.setup(); from django.contrib.sessions.models import Session; Session.objects.all().delete()"

echo.
echo ============================================================================
echo   Demo Accounts ^(Seeded^):
echo     ADMIN    : admin_cho     / AdminPass123!
echo     STAFF    : staff_ama     / StaffPass123!
echo     RIDER    : rider_kofi    / RiderPass123!
echo     CUSTOMER : customer_akua / CustomerPass123!
echo.
echo   Key URLs:
echo     Sign In Portal      : http://localhost:8000/accounts/login/  ^(launches automatically^)
echo     Customer Storefront : http://localhost:8000/
echo     Admin Dashboard     : http://localhost:8000/dashboard/
echo     Live Order Board    : http://localhost:8000/dashboard/orders/board/
echo     Rider Dashboard     : http://localhost:8000/delivery/rider/
echo     Menu Catalog        : http://localhost:8000/menu/
echo     Django Admin        : http://localhost:8000/admin/
echo     REST API Root       : http://localhost:8000/api/
echo ============================================================================
echo.
echo [5/5] Starting ASGI/Daphne server ^(all devices on local Wi-Fi supported^)...
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:8000/accounts/login/"
".venv\Scripts\python.exe" manage.py runserver 0.0.0.0:8000

pause
endlocal
