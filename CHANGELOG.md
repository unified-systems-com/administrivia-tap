# Changelog

## [0.5.2](https://github.com/unified-systems-com/administrivia-tap/compare/v0.5.1...v0.5.2) (2027-01-02)


### Bug Fixes

* require tap 0.10.0 ([09984c5](https://github.com/unified-systems-com/administrivia-tap/commit/09984c507b53e0103d882951fab9358d1c73328a))
* require tap 0.10.0 ([3a62e37](https://github.com/unified-systems-com/administrivia-tap/commit/3a62e372e7a1efedf3adbdef97c56480057d6f6d))

## [0.5.1](https://github.com/unified-systems-com/administrivia-tap/compare/v0.5.0...v0.5.1) (2027-01-01)


### Bug Fixes

* drop the entity pages core now owns ([3383d5a](https://github.com/unified-systems-com/administrivia-tap/commit/3383d5ac994d3324ae77ddbafd422de2a2ccfb32))
* drop the entity pages core now owns ([7d96212](https://github.com/unified-systems-com/administrivia-tap/commit/7d96212c9ed490e582b293fc692fc27752b2162e))

## [0.5.0](https://github.com/unified-systems-com/administrivia-tap/compare/v0.4.3...v0.5.0) (2026-12-31)


### ⚠ BREAKING CHANGES

* requires tap 0.10; tap 0.9 and earlier are no longer supported.

### Bug Fixes

* run on tap 0.10 ([7584444](https://github.com/unified-systems-com/administrivia-tap/commit/7584444629159b8095cd05a1c79d9d33cc8b353f))

## [0.4.3](https://github.com/unified-systems-com/administrivia-tap/compare/v0.4.2...v0.4.3) (2026-12-19)


### Bug Fixes

* **grift:** name the batch detail page on the roster panel's own config ([af5ad26](https://github.com/unified-systems-com/administrivia-tap/commit/af5ad26dfc20d57562197331e3289e11a4f16562))
* **grift:** name the batch detail page on the roster panel's own config ([0b2b9ae](https://github.com/unified-systems-com/administrivia-tap/commit/0b2b9ae67a5f96651820c630337f88af700ea418))

## [0.4.2](https://github.com/unified-systems-com/administrivia-tap/compare/v0.4.1...v0.4.2) (2026-12-07)


### Bug Fixes

* raise the tap floor to v0.7.1 with the boot-record identity block (tap[#1760](https://github.com/unified-systems-com/administrivia-tap/issues/1760)) ([7257c07](https://github.com/unified-systems-com/administrivia-tap/commit/7257c070b267cc2b674892a7976898c9309deaea))
* raise the tap floor to v0.7.1 with the boot-record identity block (tap[#1760](https://github.com/unified-systems-com/administrivia-tap/issues/1760)) ([611c914](https://github.com/unified-systems-com/administrivia-tap/commit/611c9143ae1bac2c28f448609cd7685f7befc7ef))

## [0.4.1](https://github.com/unified-systems-com/administrivia-tap/compare/v0.4.0...v0.4.1) (2026-12-04)


### Features

* show a running CARES run's progress on its run page and pill ([515726a](https://github.com/unified-systems-com/administrivia-tap/commit/515726a8e3e8b789692693049fe8ffb63c9abab3))
* show a running CARES run's progress on its run page and pill (requires tap 0.6.5) ([916d570](https://github.com/unified-systems-com/administrivia-tap/commit/916d5704e5b6d0af3e5977d5dd2cf5b3c519b144))


### Bug Fixes

* a malformed progress entry never breaks a running run's page ([73239bf](https://github.com/unified-systems-com/administrivia-tap/commit/73239bf0a2a28591611fe63cc1ede4a1ff8cdd66))

## [0.4.0](https://github.com/unified-systems-com/administrivia-tap/compare/v0.3.1...v0.4.0) (2026-12-02)


### ⚠ BREAKING CHANGES

* **cares:** needs the tap release that carries the run report; it does not run on tap 0.6.3.

### Features

* **cares:** read runs through the run convention and the run report ([bf621eb](https://github.com/unified-systems-com/administrivia-tap/commit/bf621eb8e985e338c40d9cd122a557da6b06c9dc))
* **cares:** run-configuration pages, Run per configuration, configuration column ([#51](https://github.com/unified-systems-com/administrivia-tap/issues/51)) ([8dd4ab8](https://github.com/unified-systems-com/administrivia-tap/commit/8dd4ab8692a7c749bc55a70cde0841b6ff27ff42))
* **cares:** the configuration list reads the last run's conclusion from core ([1e3f654](https://github.com/unified-systems-com/administrivia-tap/commit/1e3f6543df1240c0e13efba4ee67ba265cce8d6c))

## [0.3.1](https://github.com/unified-systems-com/administrivia-tap/compare/v0.3.0...v0.3.1) (2026-11-29)


### Features

* administrator's dashboard on the /administrivia landing ([d4d792b](https://github.com/unified-systems-com/administrivia-tap/commit/d4d792b7b570e996177648066470575a075dbcc7))
* administrator's dashboard on the /administrivia landing ([1c3523d](https://github.com/unified-systems-com/administrivia-tap/commit/1c3523dedc35a700b9e6dbb68ad614104e1ba2d4))
* list the emitters a plugin ships on its detail page ([39399e4](https://github.com/unified-systems-com/administrivia-tap/commit/39399e4101887d8e652a9aa8805acd6838c73c97))
* list the emitters a plugin ships on its detail page ([8d4833f](https://github.com/unified-systems-com/administrivia-tap/commit/8d4833fcd8c05678ec0bf30f3f240e59cb1a13db))


### Bug Fixes

* **spec:** give the emitters-listed criterion its own ACID ([28d080f](https://github.com/unified-systems-com/administrivia-tap/commit/28d080f233eda99849f424359afac35a50fcb579))

## [0.3.0](https://github.com/unified-systems-com/administrivia-tap/compare/v0.2.4...v0.3.0) (2026-11-29)


### ⚠ BREAKING CHANGES

* requires TAP >= 0.6.0. The restamped GRIFT headers are refused by older cores' schemas, and 0.6.0 refuses the old ones.

### Features

* restamp GRIFT documents at the TAP 0.6.0 record floors ([79484a2](https://github.com/unified-systems-com/administrivia-tap/commit/79484a24832c18954801beb064c5790faf698499))

## [0.2.4](https://github.com/unified-systems-com/administrivia-tap/compare/v0.2.3...v0.2.4) (2026-11-25)


### Bug Fixes

* raise requires_tap to 0.4.9 (GRIFT format "1" documents) ([cf322d9](https://github.com/unified-systems-com/administrivia-tap/commit/cf322d9724de029f10fc552098c828099538ffa9))
* raise requires_tap to 0.4.9 (GRIFT format "1" documents) ([daf6fa2](https://github.com/unified-systems-com/administrivia-tap/commit/daf6fa2f7dd045c15a3b9bafe8c408a83f9162ad))

## [0.2.3](https://github.com/unified-systems-com/administrivia-tap/compare/v0.2.2...v0.2.3) (2026-11-25)


### Miscellaneous Chores

* release 0.2.3 ([30a3401](https://github.com/unified-systems-com/administrivia-tap/commit/30a34019635d30403e6cf92cf6c4da6cb5b53242))

## [0.2.2](https://github.com/unified-systems-com/administrivia-tap/compare/v0.2.1...v0.2.2) (2026-10-25)


### Bug Fixes

* **plugins:** the Plugins page no longer prints a Tabulator template comment ([#34](https://github.com/unified-systems-com/administrivia-tap/issues/34)) ([6abbae4](https://github.com/unified-systems-com/administrivia-tap/commit/6abbae4643ad296bb76c073d37b20ba30a22c986))

## [0.2.1](https://github.com/unified-systems-com/administrivia-tap/compare/v0.2.0...v0.2.1) (2026-10-21)


### Features

* **plugin_status:** whole-row click to the plugin detail page ([#29](https://github.com/unified-systems-com/administrivia-tap/issues/29)) ([16e4db9](https://github.com/unified-systems-com/administrivia-tap/commit/16e4db974243e13b0517febcf8fde82fd434e4cc))


### Bug Fixes

* **boot:** pin the commit beside every git source's rev in the CI record ([e9e7cee](https://github.com/unified-systems-com/administrivia-tap/commit/e9e7cee9210cd742b65202990b8d85b4d264e726))
* **boot:** pin the commit beside every git source's rev in the CI record [via bom-bom] ([cb9ae8b](https://github.com/unified-systems-com/administrivia-tap/commit/cb9ae8b1c6e45696971b5fcf3aecd12362c5dac4))
* **cares:** CARES page stylesheets read the theme palette, not literal hex ([#32](https://github.com/unified-systems-com/administrivia-tap/issues/32)) ([e344ece](https://github.com/unified-systems-com/administrivia-tap/commit/e344ece651ba33029ca358dfdf498fd46ecadd65))
