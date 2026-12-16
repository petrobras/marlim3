/*
 * celRad.h
 *
 *  Created on: 14 de out. de 2023
 *      Author: Eduardo
 */

#ifndef CELRAD_SIMPLES_H_
#define CELRAD_SIMPLES_H_
#define _USE_MATH_DEFINES

#include "Matriz.h"
#include "PropFlu.h"
#include "PropFluCol.h"
#include "Vetor.h"
#include "estruturasPoroso.h"
#include "SimulationContext.h"
#include <algorithm>
#include <fstream>
#include <math.h>
#include <stdlib.h>

using namespace std;

class celradSimp {
  public:
    ProFluCol fluc;
    ProFlu flup;
    double drcamada;
    double PcamadaR;
    double Pcamada;
    double PcamadaL;
    double QcamadaR;
    double QcamadaL;

    double QwcamadaR;
    double QwcamadaL;
    double QfcamadaR;
    double QfcamadaL;
    double QgcamadaR;
    double QgcamadaL;

    double PcamadaRsP;
    double PcamadasP;
    double PcamadaLsP;
    double QcamadaRsP;
    double QcamadaLsP;

    double QwcamadaRsP;
    double QwcamadaLsP;
    double QfcamadaRsP;
    double QfcamadaLsP;
    double QgcamadaRsP;
    double QgcamadaLsP;

    double PcamadaRsF;
    double PcamadasF;
    double PcamadaLsF;
    double QcamadaRsF;
    double QcamadaLsF;

    double QwcamadaRsF;
    double QwcamadaLsF;
    double QfcamadaRsF;
    double QfcamadaLsF;
    double QgcamadaRsF;
    double QgcamadaLsF;

    double Qwini;
    double Qfini;
    double Qgini;

    double volCel;
    double cflCel;

    double Piter;
    double Pint;
    double presRes;
    double presRes2;
    double Pini;
    double QiniR;
    double QiniL;
    double dt;
    double zD1;
    double zD;
    double zD0;
    double r1;
    double r0;
    double rm;
    double tRes;
    double kXL;
    double kXR;
    double kYL;
    double kYR;
    double poro;
    double compresPoro;
    int icel;
    Vcr<double> localvet;
    FullMtx<double> localmat;

    double dtSF;
    double dtSW;
    double dh;

    int condiTparede;
    int ncel;

    double sFR;
    double sF;
    double sFL;
    double sFini;
    double sFiter;
    double sWR;
    double sW;
    double sWL;
    double sWini;
    double sWiter;
    double sFRes;
    double sWRes;
    double sWPoc;

    double pmed1;
    double slmed1;
    double samed1;
    double pmed0;
    double slmed0;
    double samed0;

    double vbo;
    double vboIni;
    double rhostd;
    double rhogstd;
    double rhoa;

    double rhoP1;
    double rhoP;
    double rhoPIni;
    double rhoP0;

    double rhogP1;
    double rhogP;
    double rhogPIni;
    double rhogP0;

    double rhog1;
    double rhog0;

    double rho1;
    double rho0;

    double rhoa1;
    double rhoa0;

    double rhoPa1;
    double rhoPa;
    double rhoPaIni;
    double rhoPa0;

    double mif1;
    double mif0;
    double mig1;
    double mig0;
    double mia1;
    double mia0;

    double kmed1;
    double kmed0;
    double kmedG1;
    double kmedG0;
    double kmedA1;
    double kmedA0;
    double pcFG1;
    double pcFGm;
    double pcFG0;
    double pcAF1;
    double pcAFm;
    double pcAF0;
    double pcAG1;
    double pcAGm;
    double pcAG0;

    double kabsol1;
    double kabsol0;

    double darcyF1;
    double darcyF0;
    double darcyG1;
    double darcyG0;
    double darcyA1;
    double darcyA0;

    double rQcamadaL;
    double rQcamadaR;
    double drQ;
    double drP1;
    double drP0;

    double dPdT;

    tabelaPemRelOA kRelFACel;
    tabelaPemRelOG kRelFGCel;
    tabelaPresCapOA pcFACel;
    tabelaPresCapGO pcGFCel;
    tabelaPresCapGA pcGACel;

    double satConata;
    double ip;

    int reiniciaSL;
    int reiniciaSW;

    double alf;
    double alf1;
    double alf0;
    double alfmed1;
    double alfmed0;

    double AguaLivreFrac;

    int tipoModelOleo;
    double compOleo;
    double rhoRef;
    double pBolha;

    double VolLeveST;
    double VolPesaST;
    double VolAguaST;

    SimulationContext *vg1dSP;

    celradSimp(SimulationContext *Vvg1dSP = 0, int vncel = 0, int vicel = 0, double vr0 = 0., double vr1 = 0., double vrm = 0., double vKXL = 0., double vKXR = 0.,
               double vKYL = 0., double vKYR = 0., double vporo = 0., double vcompresPoro = 0., double vPcamada = 0, double vPint = 0.,
               double vpresRes2 = 0., double vpresRes = 0., double vQL = 0., double vQR = 0, double vtRes = 0, double vdt = 0,
               double vzD0 = 0, double vzD = 0,
               double vzD1 = 0, double vdh = 1, double vsF = 0, double vsW = 0, double vsFRes = 0,
               double vsWPoc = 0, double vsWRes = 0,
               double vsatConata = 0, const double vip = 1., tabelaPemRelOA vkRelFA = tabelaPemRelOA(),
			   tabelaPemRelOG vkRelFG = tabelaPemRelOG(),
               tabelaPresCapOA vpcFA = tabelaPresCapOA(), tabelaPresCapGO vpcGO = tabelaPresCapGO(),
			   tabelaPresCapGA vpcGA = tabelaPresCapGA(),ProFluCol vfluc = ProFluCol(), ProFlu vflup = ProFlu());

    celradSimp(const celradSimp &); // construtor por copia
    celradSimp &operator=(const celradSimp &);
    double interpolaTabela(int nserie, double valx, double *x, double *y);
    double fkF(double satW, double satG);
    double dFW(double satW, double satG);
    void calcVazFWG();
    double cflF();
    double cflA();
    void evoluiSF(int &reinicia, int ciclo, double dpdt = 0.);
    void evoluiSW(int &reinicia, int ciclo, double dpdt = 0);
    void transcel(int idisc);
    void FeiticoDoTempo();
    void FeiticoDoTempoPQ();
};

#endif /* CELRAD_SIMPLES_H_ */
