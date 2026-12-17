#ifndef UNITCONVERSIONS_H_
#define UNITCONVERSIONS_H_

/// Unit conversion factors at double precision. Pressure is carried in kgf/cm^2
/// and temperature in degrees Celsius; the correlations ask for SI or field units.
namespace units {

inline constexpr double kPascalPerKgfPerCm2 = 98066.5;
inline constexpr double kPascalPerAtmosphere = 101325.;

inline constexpr double kZeroCelsiusInKelvin = 273.15;
inline constexpr double kZeroFahrenheitInRankine = 459.67;

inline constexpr double celsiusToFahrenheit(double celsius) {
    return 1.8 * celsius + 32;
}

/// The centimetre per metre, and per inch: 2.54 cm by definition.
inline constexpr double kCentimetrePerMetre = 100.;
inline constexpr double kCentimetrePerInch = 2.54;

inline constexpr double kSecondsPerDay = 86400.;
inline constexpr double kPascalSecondPerCentipoise = 1.e-3;

static_assert(kPascalPerKgfPerCm2 == 98066.5);
static_assert(kPascalPerAtmosphere == 101325.);
static_assert(kZeroCelsiusInKelvin == 273.15);
static_assert(kZeroFahrenheitInRankine == 459.67);
static_assert(kCentimetrePerMetre == 100.);
static_assert(kCentimetrePerInch == 2.54);
static_assert(kSecondsPerDay == 86400.);
static_assert(kPascalSecondPerCentipoise == 1.e-3);
static_assert(celsiusToFahrenheit(0.) == 32. && celsiusToFahrenheit(100.) == 212.);

}  // namespace units

#endif  // UNITCONVERSIONS_H_
