#ifndef SISPRODSETUPINTERNAL_H_
#define SISPRODSETUPINTERNAL_H_

#include "SisProdConstants.h"

#include <iosfwd>
#include <string>
#include <vector>

class Cel;
class ProFlu;
template <class T> class FullMtx;

namespace {

/// Applies an operation to liquid, IPR, multiple-source and porous-reservoir
/// fluids, in source order. Gas-injection fluids are excluded. A contextual
/// operation receives the source cell's or reservoir cell's pressure and temperature.
/// Unary operations do not read the pressure or temperature values.
template <typename Apply>
void forEachSourceFluid(Cel &cell, Apply &&apply);

/// Reads one row of a PVTSim table file: skips words up to `name`, then
/// converts the numbers on the rest of that line into row[0] to row[last].
template <typename Row, typename Convert>
void readPvtSimRow(std::ifstream &file, std::string &word, const char *name, Row &row, int last, Convert convert);

/// Replaces the output file with a matrix and an optional quantity header.
void writeTable(const std::string &path, const FullMtx<double> &table, const std::string &header = "");

/// Evaluates reduced Rs/Rsb at a grid point above the temperature cutoff,
/// with pressure in kgf/cm2, temperature in Celsius and bubble pressure in psi.
double reducedSolutionGasRatio(double pressure, double temperature, double bubblePressure, const ProFlu &fluid);

/// Selects the inlet accessory from the production-fluid code.
sisprod::AccessoryKind inletSourceKind(int fluidType);

/// Assigns zero-flow multiple, liquid and gas sources using the inlet fluids
/// and, for the multiple source, its temperature.
void attachEmptySources(Cel &cell, Cel &inlet);

}  // namespace

#endif  // SISPRODSETUPINTERNAL_H_
