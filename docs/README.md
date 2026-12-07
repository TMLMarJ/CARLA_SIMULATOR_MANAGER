# Dokumentacja CARLA Simulator Manager

Instrukcje dla nowego użytkownika znajdują się w głównym
[README](../README.md). Rozszerzona instalacja Windows jest opisana w
[INSTALLATION.md](../INSTALLATION.md), a Linux i WSL2 w
[LINUX_SETUP.md](LINUX_SETUP.md).

## Dokumenty kanoniczne

- [Architektura](ARCHITECTURE.md)
- [Struktura projektu](PROJECT_STRUCTURE.md)
- [Komunikacja klient–serwer CARLA](CARLA_COMMUNICATION.md)
- [Funkcjonalności GUI](GUI_FUNCTIONALITIES.md)
- [Configuration Management](CONFIGURATION_MANAGEMENT.md)
- [Movement Control](MOVEMENT_CONTROL.md)
- [Testowanie i weryfikacja](TESTING.md)
- [Audyt kompatybilności Linux](LINUX_COMPATIBILITY_AUDIT.md)
- [Materiał techniczny do pracy inżynierskiej](THESIS_TECHNICAL_REFERENCE.md)

Dokumenty w `architecture/` rozwijają wybrane zagadnienia na potrzeby
programistyczne i pracy inżynierskiej:

- [przegląd architektury](architecture/OVERVIEW.md),
- [moduły i zależności](architecture/MODULES.md),
- [komunikacja z CARLA](architecture/CARLA_COMMUNICATION.md),
- [przepływ danych](architecture/DATA_FLOW.md),
- [architektura funkcjonalności](architecture/FEATURES.md).

W razie rozbieżności pierwszeństwo mają aktualny kod i dokumenty kanoniczne.
Kod Configuration Management znajduje się w `world_configurations/`. Jedynie
historyczne nazwy pól i schematu zapisanych plików zachowano dla zgodności.

## Testy i workflow

- [Organizacja testów jednostkowych](testing/UNIT_TESTS.md)
- [Audyt pokrycia funkcjonalnego](testing/TEST_COVERAGE.md)
- [Manualna checklista E2E](testing/MANUAL_E2E_CHECKLIST.md)
- [Katalog testów](../tests/)
- [Workflow projektu](../WORKFLOW.md)

Wyników testów mockowanych nie należy przedstawiać jako zaliczonego E2E z
prawdziwym serwerem CARLA.
