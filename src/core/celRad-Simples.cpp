/*
 * celRad.cpp
 *
 *  Created on: 14 de out. de 2023
 *      Author: Eduardo
 */
#include "celRad-Simples.h"


celradSimp::celradSimp(SimulationContext* Vvg1dSP, int vncel,int vicel,double vr0, double vr1, double vrm,double vkXL,double vkXR,
		double vkYL,double vkYR,double vporo,double vcompresPoro,double vPcamada,double vPint,
		double vpresRes2,double vpresRes,double vQL, double vQR, double vtRes, double vdt, double vzD0,
		double vzD,
		double vzD1,double vdh,double vsF,double vsW,double vsFRes,
		double vsWPoc,double vsWRes,
		double vsatConata,const double vip,tabelaPemRelOA vkRelFA,tabelaPemRelOG vkRelFG,tabelaPresCapOA vpcFA,tabelaPresCapGO vpcGO,
		tabelaPresCapGA vpcGA,ProFluCol vfluc, ProFlu vflup):
		localvet(4),localmat(4,11){

	vg1dSP=Vvg1dSP;
	tipoModelOleo=0;
	compOleo=1e-5;
	rhoRef=900;

	ncel=vncel;
	icel=vicel;

    condiTparede=0;

    zD1=vzD1;
    zD=vzD;
    zD0=vzD0;
    r0=vr0;
    r1=vr1;
    rm=vrm;
    drcamada=r1-r0;

    kXL=vkXL;
    kXR=vkXR;
    kYL=vkYL;
    kYR=vkYR;
    poro=vporo;
    compresPoro=vcompresPoro;


    PcamadaR=vPcamada;
    Pcamada=vPcamada;
    PcamadaL=vPcamada;
    Pini=Pcamada;
    Piter=vPcamada;
    Pint=vPint;
    presRes=vpresRes;
    presRes2=vpresRes2;
    QcamadaL=vQL;
    QcamadaR=vQR;
    QiniL=vQL;
    QiniR=vQR;
    tRes=vtRes;
    dt=vdt;
    dh=vdh;
    dPdT=0.;

	fluc=vfluc;
	flup=vflup;


	condiTparede=0;
	dtSF=dt;
	dtSW=dt;

	sFR=vsF;
	sF=vsF;
	sFL=vsF;
	sFini=vsF;
	sFiter=vsF;
	sWR=vsW;
	sW=vsW;
	sWL=vsW;
	sWini=vsW;
	sWiter=vsW;
	sFRes=vsFRes;
	sWRes=vsWRes;
	sWPoc=vsWPoc;

	kRelFACel=vkRelFA;
	kRelFGCel=vkRelFG;
	pcFACel=vpcFA;
	pcGFCel=vpcGO;
	pcGACel=vpcGA;

	satConata=vsatConata;
	ip=vip;

	QwcamadaR=0;
	QwcamadaL=0;
	QfcamadaR=0;
	QfcamadaL=0;
	QgcamadaR=0;
	QgcamadaL=0;
	Qwini=0;
	Qfini=0;
	Qgini=0;

	double rq1=0.5*(r1+rm);
	double rq0=0.5*(rm+r0);
	volCel=M_PI*(rq1*rq1-rq0*rq0);
	cflCel=1.;

	rQcamadaL=0.5*(rm+r0);
	rQcamadaR=0.5*(r1+rm);
	drQ=rQcamadaR-rQcamadaL;
	drP1=r1-rm;
	drP0=rm-r0;

	pmed1=0.5*(PcamadaR+Pcamada);
	slmed1=0.5*(sFR+sF);
	samed1=0.5*(sWR+sW);
	pmed0=0.5*(Pcamada+PcamadaL);
	slmed0=0.5*(sF+sFL);
	samed0=0.5*(sW+sWL);

	 if(flup.flashCompleto==2){
	       flup.atualizaPropComp(Pcamada,  tRes,-1,NULL,NULL,0);
	 }

		if(ncel>0){
			vbo=flup.BOFunc(Pcamada, tRes);
			vboIni=vbo;
			rhostd=1000.*141.5/(131.5+flup.API);
			rhogstd=flup.MasEspGas(1.033, 20.);
			rhoa=flup.MasEspAgua(Pcamada, tRes);

			rhoP1=flup.MasEspoleo(PcamadaR, tRes);
			rhoP=flup.MasEspoleo(Pcamada, tRes);
			rhoPIni=rhoP;
			rhoP0=flup.MasEspoleo(PcamadaL, tRes);

			rhogP1=flup.MasEspGas(PcamadaR, tRes);
			rhogP=flup.MasEspGas(Pcamada, tRes);
			rhogPIni=rhogP;
			rhogP0=flup.MasEspGas(PcamadaL, tRes);

			rhog1=flup.MasEspGas(pmed1, tRes);
			rhog0=flup.MasEspGas(pmed0, tRes);

			rho1=flup.MasEspoleo(pmed1, tRes);
			rho0=flup.MasEspoleo(pmed0, tRes);

			rhoa1=flup.MasEspAgua(pmed1, tRes);
			rhoa0=flup.MasEspAgua(pmed0, tRes);

			rhoPa1=flup.MasEspAgua(PcamadaR, tRes);
			rhoPa=rhoa;
			rhoPaIni=rhoPa;
			rhoPa0=flup.MasEspAgua(PcamadaL, tRes);

			mif1=flup.ViscOleo(pmed1, tRes)/1000.;
			mif0=flup.ViscOleo(pmed0, tRes)/1000.;
			mig1=flup.ViscGas(pmed1, tRes)/1000.;
			mig0=flup.ViscGas(pmed0, tRes)/1000.;
			mia1=flup.VisAgua(tRes)/1000.;
			mia0=flup.VisAgua(tRes)/1000.;

			double tit=flup.FracMassHidra(Pcamada, tRes);
			alf=0*tit+1*(tit/rhogP)/((tit/rhogP)+((1.-tit)/rhoP));
			tit=flup.FracMassHidra(PcamadaR, tRes);
			alf1=0*tit+1*(tit/rhogP1)/((tit/rhogP1)+((1.-tit)/rhoP1));
			tit=flup.FracMassHidra(PcamadaL, tRes);
			alf0=0*tit+1*(tit/rhogP0)/((tit/rhogP0)+((1.-tit)/rhoP0));
			tit=flup.FracMassHidra(pmed1, tRes);
			alfmed1=0*tit+1*(tit/rhog1)/((tit/rhog1)+((1.-tit)/rho1));
			tit=flup.FracMassHidra(pmed1, tRes);
			alfmed0=0*tit+1*(tit/rhog0)/((tit/rhog0)+((1.-tit)/rho0));
		}
		else{
			vbo=1.;
			vboIni=vbo;
			rhostd=1000.;
			rhogstd=1.22;
			rhoa=1000.;

			rhoP1=1000.;
			rhoP=1000.;
			rhoPIni=rhoP;
			rhoP0=1000.;

			rhogP1=1000.;
			rhogP=1000.;
			rhogPIni=rhogP;
			rhogP0=1000.;

			rhog1=1000.;
			rhog0=1000.;

			rho1=1000.;
			rho0=1000.;

			rhoa1=1000.;
			rhoa0=1000.;

			rhoPa1=1000.;
			rhoPa=rhoa;
			rhoPaIni=rhoPa;
			rhoPa0=1000.;

			mif1=1./1000.;
			mif0=1./1000.;
			mig1=1./1000.;
			mig0=1./1000.;
			mia1=1./1000.;
			mia0=flup.VisAgua(tRes)/1000.;

			double tit=1.;
			alf=0*tit+1*(tit/rhogP)/((tit/rhogP)+((1.-tit)/rhoP));
			tit=1.;
			alf1=0*tit+1*(tit/rhogP1)/((tit/rhogP1)+((1.-tit)/rhoP1));
			tit=1.;
			alf0=0*tit+1*(tit/rhogP0)/((tit/rhogP0)+((1.-tit)/rhoP0));
			tit=1.;
			alfmed1=0*tit+1*(tit/rhog1)/((tit/rhog1)+((1.-tit)/rho1));
			tit=1.;
			alfmed0=0*tit+1*(tit/rhog0)/((tit/rhog0)+((1.-tit)/rho0));
		}

	if(kRelFGCel.npont>0 && kRelFACel.npont>0 && pcGFCel.npont>0 && pcFACel.npont>0){
		kmed1=fkF(samed1, 1.-slmed1);
		kmed0=fkF(samed0, 1.-slmed0);
		kmedG1=interpolaTabela(kRelFGCel.npont, 1.-slmed1, kRelFGCel.satG, kRelFGCel.permRelG);
		kmedG0=interpolaTabela(kRelFGCel.npont, 1.-slmed0, kRelFGCel.satG, kRelFGCel.permRelG);
		kmedA1=interpolaTabela(kRelFACel.npont, samed1, kRelFACel.satW, kRelFACel.permRelW);
		kmedA0=interpolaTabela(kRelFACel.npont, samed0, kRelFACel.satW, kRelFACel.permRelW);
		pcFG1=interpolaTabela(pcGFCel.npont, 1.-sFR, pcGFCel.satG, pcGFCel.presCapGO);
		pcFGm=interpolaTabela(pcGFCel.npont, 1.-sF, pcGFCel.satG, pcGFCel.presCapGO);
		pcFG0=interpolaTabela(pcGFCel.npont, 1.-sFL, pcGFCel.satG, pcGFCel.presCapGO);
		pcAF1=interpolaTabela(pcFACel.npont, sWR, pcFACel.satW, pcFACel.presCapOW);
		pcAFm=interpolaTabela(pcFACel.npont, sW, pcFACel.satW, pcFACel.presCapOW);
		pcAF0=interpolaTabela(pcFACel.npont, sWL, pcFACel.satW, pcFACel.presCapOW);
		pcAG1=interpolaTabela(pcGACel.npont, sWR, pcGACel.satW, pcGACel.presCapGW);
		pcAGm=interpolaTabela(pcGACel.npont, sW, pcGACel.satW, pcGACel.presCapGW);
		pcAG0=interpolaTabela(pcGACel.npont, sWL, pcGACel.satW, pcGACel.presCapGW);
	}
	else{
		kmed1=0;
		kmed0=0;
		kmedG1=0;
		kmedG0=0;
		kmedA1=0;
		kmedA0=0;
		pcFG1=0;
		pcFGm=0;
		pcFG0=0;
		pcAF1=0;
		pcAFm=0;
		pcAF0=0;
		pcAG1=0;
		pcAGm=0;
		pcAG0=0;
	}

	kabsol1=sqrt(kXR*kYR);
	kabsol0=sqrt(kXL*kYL);

	darcyF1=kmed1*kabsol1*98066.22/((1.-alfmed1)*mif1+alfmed1*mig1);
	darcyF0=kmed0*kabsol0*98066.22/((1.-alfmed0)*mif0+alfmed0*mig0);
	darcyG1=kmedG1*kabsol1*98066.22/mig1;
	darcyG0=kmedG0*kabsol0*98066.22/mig0;
	darcyA1=kmedA1*kabsol1*98066.22/mia1;
	darcyA0=kmedA0*kabsol0*98066.22/mia0;

	reiniciaSL=0;
	reiniciaSW=0;

	AguaLivreFrac=0.;
	pBolha=1000.;

}

celradSimp::celradSimp(const celradSimp& vcel):
		localvet(4),localmat(4,11){

	vg1dSP=vcel.vg1dSP;
	ncel=vcel.ncel;
	icel=vcel.icel;

    condiTparede=0;

    zD1=vcel.zD1;
    zD=vcel.zD;
    zD0=vcel.zD0;
    r0=vcel.r0;
    r1=vcel.r1;
    rm=vcel.rm;
    drcamada=r1-r0;

    kXL=vcel.kXL;
    kXR=vcel.kXR;
    kYL=vcel.kYL;
    kYR=vcel.kYR;
    poro=vcel.poro;
    compresPoro=vcel.compresPoro;

    PcamadaR=vcel.PcamadaR;
    Pcamada=vcel.Pcamada;
    PcamadaL=vcel.PcamadaL;
    Pini=vcel.Pini;
    Piter=vcel.Piter;
    Pint=vcel.Pint;
    presRes=vcel.presRes;
    presRes2=vcel.presRes2;
    QcamadaL=vcel.QcamadaL;
    QcamadaR=vcel.QcamadaR;
    QiniL=vcel.QiniL;
    QiniR=vcel.QiniR;
    tRes=vcel.tRes;
    dt=vcel.dt;
    dh=vcel.dh;
    dPdT=vcel.dPdT;

	fluc=vcel.fluc;
	flup=vcel.flup;
	 if(flup.flashCompleto==2){
	       flup.atualizaPropComp(Pcamada,  tRes,-1,NULL,NULL,0);
	 }


	condiTparede=0;
	dtSF=vcel.dtSF;
	dtSW=vcel.dtSW;

	sFR=vcel.sF;
	sF=vcel.sF;
	sFL=vcel.sF;
	sFini=vcel.sF;
	sFiter=vcel.sF;
	sWR=vcel.sW;
	sW=vcel.sW;
	sWL=vcel.sW;
	sWini=vcel.sW;
	sWiter=vcel.sW;
	sFRes=vcel.sFRes;
	sWRes=vcel.sWRes;
	sWPoc=vcel.sWPoc;

	kRelFACel=vcel.kRelFACel;
	kRelFGCel=vcel.kRelFGCel;
	pcFACel=vcel.pcFACel;
	pcGFCel=vcel.pcGFCel;
	pcGACel=vcel.pcGACel;

	satConata=vcel.satConata;
	ip=vcel.ip;

	QwcamadaR=vcel.QwcamadaR;
	QwcamadaL=vcel.QwcamadaL;
	QfcamadaR=vcel.QfcamadaR;
	QfcamadaL=vcel.QfcamadaL;
	QgcamadaR=vcel.QgcamadaR;
	QgcamadaL=vcel.QgcamadaL;
	Qwini=vcel.Qwini;
	Qfini=vcel.Qfini;
	Qgini=vcel.Qgini;

	volCel=vcel.volCel;
	cflCel=vcel.cflCel;

	rQcamadaL=vcel.rQcamadaL;
	rQcamadaR=vcel.rQcamadaR;
	drQ=vcel.drQ;
	drP1=vcel.drP1;
	drP0=vcel.drP0;

	pmed1=vcel.pmed1;
	slmed1=vcel.slmed1;
	samed1=vcel.samed1;
	pmed0=vcel.pmed0;
	slmed0=vcel.slmed0;
	samed0=vcel.samed0;

	vbo=vcel.vbo;
	vboIni=vcel.vboIni;
	rhostd=vcel.rhostd;
	rhogstd=vcel.rhogstd;
	rhoa=vcel.rhoa;

	rhoP1=vcel.rhoP1;
	rhoP=vcel.rhoP;
	rhoPIni=vcel.rhoPIni;
	rhoP0=vcel.rhoP0;

	rhogP1=vcel.rhogP1;
	rhogP=vcel.rhogP;
	rhogPIni=vcel.rhogPIni;
	rhogP0=vcel.rhogP0;

	rhog1=vcel.rhog1;
	rhog0=vcel.rhog0;

	rho1=vcel.rho1;
	rho0=vcel.rho0;

	rhoa1=vcel.rhoa1;
	rhoa0=vcel.rhoa0;

	rhoPa1=vcel.rhoPa1;
	rhoPa=rhoa;
	rhoPaIni=vcel.rhoPaIni;
	rhoPa0=vcel.rhoPa0;

	mif1=vcel.mif1;
	mif0=vcel.mif0;
	mig1=vcel.mig1;
	mig0=vcel.mig0;
	mia1=vcel.mia1;
	mia0=vcel.mia0;

	kmed1=vcel.kmed1;
	kmed0=vcel.kmed0;
	kmedG1=vcel.kmedG1;
	kmedG0=vcel.kmedG0;
	kmedA1=vcel.kmedA1;
	kmedA0=vcel.kmedA0;
	pcFG1=vcel.pcFG1;
	pcFGm=vcel.pcFGm;
	pcFG0=vcel.pcFG0;
	pcAF1=vcel.pcAF1;
	pcAFm=vcel.pcAFm;
	pcAF0=vcel.pcAF0;
	pcAG1=vcel.pcAG1;
	pcAGm=vcel.pcAGm;
	pcAG0=vcel.pcAG0;


	kabsol1=vcel.kabsol1;
	kabsol0=vcel.kabsol0;

	darcyF1=vcel.darcyF1;
	darcyF0=vcel.darcyF0;
	darcyG1=vcel.darcyG1;
	darcyG0=vcel.darcyG0;
	darcyA1=vcel.darcyA1;
	darcyA0=vcel.darcyA0;

	reiniciaSL=vcel.reiniciaSL;
	reiniciaSW=vcel.reiniciaSW;

	alf=vcel.alf;
	alf1=vcel.alf1;
	alf0=vcel.alf0;
	alfmed1=vcel.alfmed1;
	alfmed0=vcel.alfmed0;

	AguaLivreFrac=vcel.AguaLivreFrac;

	tipoModelOleo=vcel.tipoModelOleo;
	compOleo=vcel.compOleo;
	rhoRef=vcel.rhoRef;
	pBolha=vcel.pBolha;
}

celradSimp& celradSimp::operator =(const celradSimp& vcel){
	if (this != &vcel){
		vg1dSP=vcel.vg1dSP;
		ncel=vcel.ncel;
		icel=vcel.icel;

	    condiTparede=0;

	    zD1=vcel.zD1;
	    zD=vcel.zD;
	    zD0=vcel.zD0;
	    r0=vcel.r0;
	    r1=vcel.r1;
	    rm=vcel.rm;
	    drcamada=r1-r0;

	    kXL=vcel.kXL;
	    kXR=vcel.kXR;
	    kYL=vcel.kYL;
	    kYR=vcel.kYR;
	    poro=vcel.poro;
	    compresPoro=vcel.compresPoro;


	    PcamadaR=vcel.PcamadaR;
	    Pcamada=vcel.Pcamada;
	    PcamadaL=vcel.PcamadaL;
	    Pini=vcel.Pini;
	    Piter=vcel.Piter;
	    Pint=vcel.Pint;
	    presRes=vcel.presRes;
	    presRes2=vcel.presRes2;
	    QcamadaL=vcel.QcamadaL;
	    QcamadaR=vcel.QcamadaR;
	    QiniL=vcel.QiniL;
	    QiniR=vcel.QiniR;
	    tRes=vcel.tRes;
	    dt=vcel.dt;
	    dh=vcel.dh;
	    dPdT=vcel.dPdT;

		fluc=vcel.fluc;
		flup=vcel.flup;
		if(flup.flashCompleto==2){
		       flup.atualizaPropComp(Pcamada,  tRes,-1,NULL,NULL,0);
		}


		condiTparede=0;
		dtSF=vcel.dtSF;
		dtSW=vcel.dtSW;

		sFR=vcel.sF;
		sF=vcel.sF;
		sFL=vcel.sF;
		sFini=vcel.sF;
		sFiter=vcel.sF;
		sWR=vcel.sW;
		sW=vcel.sW;
		sWL=vcel.sW;
		sWini=vcel.sW;
		sWiter=vcel.sW;
		sFRes=vcel.sFRes;
		sWRes=vcel.sWRes;
		sWPoc=vcel.sWPoc;

		kRelFACel=vcel.kRelFACel;
		kRelFGCel=vcel.kRelFGCel;
		pcFACel=vcel.pcFACel;
		pcGFCel=vcel.pcGFCel;
		pcGACel=vcel.pcGACel;

		satConata=vcel.satConata;
		ip=vcel.ip;

		QwcamadaR=vcel.QwcamadaR;
		QwcamadaL=vcel.QwcamadaL;
		QfcamadaR=vcel.QfcamadaR;
		QfcamadaL=vcel.QfcamadaL;
		QgcamadaR=vcel.QgcamadaR;
		QgcamadaL=vcel.QgcamadaL;
		Qwini=vcel.Qwini;
		Qfini=vcel.Qfini;
		Qgini=vcel.Qgini;

		volCel=vcel.volCel;
		cflCel=vcel.cflCel;

		rQcamadaL=vcel.rQcamadaL;
		rQcamadaR=vcel.rQcamadaR;
		drQ=vcel.drQ;
		drP1=vcel.drP1;
		drP0=vcel.drP0;

		pmed1=vcel.pmed1;
		slmed1=vcel.slmed1;
		samed1=vcel.samed1;
		pmed0=vcel.pmed0;
		slmed0=vcel.slmed0;
		samed0=vcel.samed0;

		vbo=vcel.vbo;
		vboIni=vcel.vboIni;
		rhostd=vcel.rhostd;
		rhogstd=vcel.rhogstd;
		rhoa=vcel.rhoa;

		rhoP1=vcel.rhoP1;
		rhoP=vcel.rhoP;
		rhoPIni=vcel.rhoPIni;
		rhoP0=vcel.rhoP0;

		rhogP1=vcel.rhogP1;
		rhogP=vcel.rhogP;
		rhogPIni=vcel.rhogPIni;
		rhogP0=vcel.rhogP0;

		rhog1=vcel.rhog1;
		rhog0=vcel.rhog0;

		rho1=vcel.rho1;
		rho0=vcel.rho0;

		rhoa1=vcel.rhoa1;
		rhoa0=vcel.rhoa0;

		rhoPa1=vcel.rhoPa1;
		rhoPa=rhoa;
		rhoPaIni=vcel.rhoPaIni;
		rhoPa0=vcel.rhoPa0;

		mif1=vcel.mif1;
		mif0=vcel.mif0;
		mig1=vcel.mig1;
		mig0=vcel.mig0;
		mia1=vcel.mia1;
		mia0=vcel.mia0;

		kmed1=vcel.kmed1;
		kmed0=vcel.kmed0;
		kmedG1=vcel.kmedG1;
		kmedG0=vcel.kmedG0;
		kmedA1=vcel.kmedA1;
		kmedA0=vcel.kmedA0;
		pcFG1=vcel.pcFG1;
		pcFGm=vcel.pcFGm;
		pcFG0=vcel.pcFG0;
		pcAF1=vcel.pcAF1;
		pcAFm=vcel.pcAFm;
		pcAF0=vcel.pcAF0;
		pcAG1=vcel.pcAG1;
		pcAGm=vcel.pcAGm;
		pcAG0=vcel.pcAG0;

		kabsol1=vcel.kabsol1;
		kabsol0=vcel.kabsol0;

		darcyF1=vcel.darcyF1;
		darcyF0=vcel.darcyF0;
		darcyG1=vcel.darcyG1;
		darcyG0=vcel.darcyG0;
		darcyA1=vcel.darcyA1;
		darcyA0=vcel.darcyA0;

		reiniciaSL=vcel.reiniciaSL;
		reiniciaSW=vcel.reiniciaSW;

		alf=vcel.alf;
		alf1=vcel.alf1;
		alf0=vcel.alf0;
		alfmed1=vcel.alfmed1;
		alfmed0=vcel.alfmed0;

		AguaLivreFrac=vcel.AguaLivreFrac;
		tipoModelOleo=vcel.tipoModelOleo;
		compOleo=vcel.compOleo;
		rhoRef=vcel.rhoRef;
		pBolha=vcel.pBolha;
	}
	return *this;
}

double celradSimp::interpolaTabela(int nserie, double valx, double* x, double* y){
	double val;
	int ind=0;
	int min=1;
	double raz;
	for (int i = 0; i <= nserie - 1; i++) {
		if (i < nserie - 1) {
			if(valx<x[0]){
				ind=0;
				min=-1;
				break;
			}
			if (valx >= x[i] && valx < x[i + 1]) {
				ind = i;
				raz = 1
						- (valx - x[i])
								/ (x[i + 1] - x[i]);
				break;
			}
		} else if (i == nserie - 1) {
			ind = i;
			raz = 1;
		}
	}

	  double inf = y[ind];
	  double sup;
	  if (ind < nserie - 1 && min>-1){
		  sup = y[ind + 1];
		  val = (inf * raz + (1 - raz) * sup);
	  }
	  else{
		  val = y[ind];
	  }

	return val;
}

double celradSimp::fkF(double satW, double satG){




	double krw=interpolaTabela(kRelFACel.npont, satW, kRelFACel.satW, kRelFACel.permRelW);
	double krow=interpolaTabela(kRelFACel.npont, satW, kRelFACel.satW, kRelFACel.permRelOW);
	double krowC=interpolaTabela(kRelFACel.npont, satConata, kRelFACel.satW, kRelFACel.permRelOW);
	double krg=interpolaTabela(kRelFGCel.npont, satG, kRelFGCel.satG, kRelFGCel.permRelG);
	double krog=interpolaTabela(kRelFGCel.npont, satG, kRelFGCel.satG, kRelFGCel.permRelOG);

	double val=krowC*(((krow/krowC)+krw)*((krog/krowC)+krg)-(krw+krg));
	if(val<0)val=0.;

	return val;
}

double celradSimp::dFW(double satW, double satG){
	double val;
	if(tipoModelOleo!=2){
		double krw=interpolaTabela(kRelFACel.npont, satW, kRelFACel.satW, kRelFACel.permRelW);
		double krow=interpolaTabela(kRelFACel.npont, satW, kRelFACel.satW, kRelFACel.permRelOW);
		double krowC=interpolaTabela(kRelFACel.npont, satConata, kRelFACel.satW, kRelFACel.permRelOW);
		double krg=interpolaTabela(kRelFGCel.npont, satG, kRelFGCel.satG, kRelFGCel.permRelG);
		double krog=interpolaTabela(kRelFGCel.npont, satG, kRelFGCel.satG, kRelFGCel.permRelOG);
		double ko=krowC*(((krow/krowC)+krw)*(1.+0*(krog/krowC)+0*krg)-(krw+0*krg));

		double fracA=krw/(ko+krw+krg);

		double satwD=satW*1.001;
		if(satwD>1)satwD=satW*0.999;
		double dsatW=satwD-satW;
		krw=interpolaTabela(kRelFACel.npont, satwD, kRelFACel.satW, kRelFACel.permRelW);
		krow=interpolaTabela(kRelFACel.npont, satwD, kRelFACel.satW, kRelFACel.permRelOW);
		ko=krowC*(((krow/krowC)+krw)*((krog/krowC)+krg)-(krw+krg));

		double fracAD=krw/(ko+krw+krg);

		val=(fracAD-fracA)/dsatW;
	}
	else{
		satG=1.-satW;
		double krw=interpolaTabela(kRelFACel.npont, satW, kRelFACel.satW, kRelFACel.permRelW);
		double krg=interpolaTabela(kRelFGCel.npont, satG, kRelFGCel.satG, kRelFGCel.permRelG);
		double fracA=krw/(krw+krg);

		double satwD=satW*1.001;
		if(satwD>1)satwD=satW*0.999;
		satG=1.-satwD;
		double dsatW=satwD-satW;
		krw=interpolaTabela(kRelFACel.npont, satwD, kRelFACel.satW, kRelFACel.permRelW);
		krg=interpolaTabela(kRelFGCel.npont, satG, kRelFGCel.satG, kRelFGCel.permRelG);
		double fracAD=krw/(krw+krg);
		val=(fracAD-fracA)/dsatW;
	}
	return val;
}

void celradSimp::calcVazFWG(){

	pmed1=0.5*(PcamadaR+Pcamada);
	slmed1=sFR;
	if((QwcamadaR+QfcamadaR)<0)slmed1=sF;
	samed1=sWR;
	if((QwcamadaR+QfcamadaR)<0)samed1=sW;
	pmed0=0.5*(Pcamada+PcamadaL);
	slmed0=sF;
	if((QwcamadaL+QfcamadaL)<0)slmed0=sFL;
	samed0=sW;
	if((QwcamadaL+QfcamadaL)<0)samed0=sWL;

	vbo=flup.BOFunc(Pcamada, tRes);
	rhoa=flup.MasEspAgua(Pcamada, tRes);

	if(tipoModelOleo==1){
		rhoP1=flup.MasEspLiq(PcamadaR, tRes);
		rhoP=flup.MasEspLiq(Pcamada, tRes);
		rhoP0=flup.MasEspLiq(PcamadaL, tRes);
	}
	else if(tipoModelOleo==0){
		rhoP1=rhoRef*(1-compOleo*(presRes2-PcamadaR));
		rhoP=rhoRef*(1-compOleo*(presRes2-Pcamada));
		rhoP0=rhoRef*(1-compOleo*(presRes2-PcamadaL));
	}
	else{
		rhoP1=0.;
		rhoP=0.;
		rhoP0=0.;
	}

	rhogP1=flup.MasEspGas(PcamadaR, tRes);
	rhogP=flup.MasEspGas(Pcamada, tRes);
	rhogP0=flup.MasEspGas(PcamadaL, tRes);

	rhog1=flup.MasEspGas(pmed1, tRes);
	rhog0=flup.MasEspGas(pmed0, tRes);

	if(tipoModelOleo==1){
		rho1=flup.MasEspLiq(pmed1, tRes);
		rho0=flup.MasEspLiq(pmed0, tRes);
	}
	else if(tipoModelOleo==0){
		rho1=rhoRef*(1-compOleo*(presRes2-pmed1));
		rho0=rhoRef*(1-compOleo*(presRes2-pmed0));
	}
	else{
		rho1=0.;
		rho0=0.;
	}

	rhoa1=flup.MasEspAgua(pmed1, tRes);
	rhoa0=flup.MasEspAgua(pmed0, tRes);

	rhoPa1=flup.MasEspAgua(PcamadaR, tRes);
	rhoPa=rhoa;
	rhoPa0=flup.MasEspAgua(PcamadaL, tRes);

	if(tipoModelOleo!=2){
		mif1=flup.ViscOleo(pmed1, tRes)/1000.;
		mif0=flup.ViscOleo(pmed0, tRes)/1000.;
	}
	else{
		mif1=0.;
		mif0=0.;
	}
	mig1=flup.ViscGas(pmed1, tRes)/1000.;
	mig0=flup.ViscGas(pmed0, tRes)/1000.;
	mia1=flup.VisAgua(tRes)/1000.;
	mia0=flup.VisAgua(tRes)/1000.;

	if(tipoModelOleo==1){
		double tit=flup.FracMassHidra(Pcamada, tRes);
		alf=0*tit+1*(tit/rhogP)/((tit/rhogP)+((1.-tit)/rhoP));
		tit=flup.FracMassHidra(PcamadaR, tRes);
		alf1=0*tit+1*(tit/rhogP1)/((tit/rhogP1)+((1.-tit)/rhoP1));
		tit=flup.FracMassHidra(PcamadaL, tRes);
		alf0=0*tit+1*(tit/rhogP0)/((tit/rhogP0)+((1.-tit)/rhoP0));
		tit=flup.FracMassHidra(pmed1, tRes);
		alfmed1=0*tit+1*(tit/rhog1)/((tit/rhog1)+((1.-tit)/rho1));
		tit=flup.FracMassHidra(pmed1, tRes);
		alfmed0=0*tit+1*(tit/rhog0)/((tit/rhog0)+((1.-tit)/rho0));
	}
	else if(tipoModelOleo==0){
		alf=0;
		alf1=0;
		alf0=0;
		alfmed1=0;
		alfmed0=0;
	}
	else{
		alf=1.;
		alf1=1.;
		alf0=1.;
		alfmed1=1.;
		alfmed0=1.;
	}

	if(tipoModelOleo!=2){
		kmed1=fkF(samed1, 1*alfmed1*(1.-samed1));
		kmed0=fkF(samed0, 1*alfmed0*(1.-samed0));
		kmedG1=0;
		kmedG0=0;
		kmedA1=interpolaTabela(kRelFACel.npont, samed1, kRelFACel.satW, kRelFACel.permRelW);
		kmedA0=interpolaTabela(kRelFACel.npont, samed0, kRelFACel.satW, kRelFACel.permRelW);
		pcFG1=0;
		pcFGm=0;
		pcFG0=0;
		pcAF1=interpolaTabela(pcFACel.npont, sWR, pcFACel.satW, pcFACel.presCapOW);
		pcAFm=interpolaTabela(pcFACel.npont, sW, pcFACel.satW, pcFACel.presCapOW);
		pcAF0=interpolaTabela(pcFACel.npont, sWL, pcFACel.satW, pcFACel.presCapOW);
		pcAG1=0;
		pcAGm=0;
		pcAG0=0;

		darcyF1=kmed1*kabsol1*98066.22/((1.-alfmed1)*mif1+alfmed1*mig1);
		darcyF0=kmed0*kabsol0*98066.22/((1.-alfmed0)*mif0+alfmed0*mig0);
		darcyG1=0;
		darcyG0=0;
		darcyA1=kmedA1*kabsol1*98066.22/mia1;
		darcyA0=kmedA0*kabsol0*98066.22/mia0;
	}
	else{
		kmed1=interpolaTabela(kRelFGCel.npont, 1.-samed1, kRelFGCel.satG, kRelFGCel.permRelG);
		kmed0=interpolaTabela(kRelFGCel.npont, 1.-samed0, kRelFGCel.satG, kRelFGCel.permRelG);
		kmedG1=interpolaTabela(kRelFGCel.npont, 1.-samed1, kRelFGCel.satG, kRelFGCel.permRelG);
		kmedG0=interpolaTabela(kRelFGCel.npont, 1.-samed0, kRelFGCel.satG, kRelFGCel.permRelG);
		kmedA1=interpolaTabela(kRelFACel.npont, samed1, kRelFACel.satW, kRelFACel.permRelW);
		kmedA0=interpolaTabela(kRelFACel.npont, samed0, kRelFACel.satW, kRelFACel.permRelW);
		pcFG1=0;
		pcFGm=0;
		pcFG0=0;
		pcAF1=0.;
		pcAFm=0.;
		pcAF0=0.;
		pcAF1=pcAG1=interpolaTabela(pcGACel.npont, sWR, pcGACel.satW, pcGACel.presCapGW);
		pcAFm=pcAGm=interpolaTabela(pcGACel.npont, sW, pcGACel.satW, pcGACel.presCapGW);
		pcAF0=pcAG0=interpolaTabela(pcGACel.npont, sWL, pcGACel.satW, pcGACel.presCapGW);

		darcyF1=0.;
		darcyF0=0.;
		darcyF1=darcyG1=kmedG1*kabsol1*98066.22/(mig1);
		darcyF0=darcyG0=kmedG0*kabsol0*98066.22/(mig0);
		darcyA1=kmedA1*kabsol1*98066.22/mia1;
		darcyA0=kmedA0*kabsol0*98066.22/mia0;
	}
}

double celradSimp::cflF(){
   double vazTot=0.;
   if((QfcamadaR+QwcamadaR)<0.)vazTot+=fabs((QfcamadaR+QwcamadaR)/(2.*M_PI));
   if((QfcamadaL+QwcamadaL)>0.)vazTot+=fabs((QfcamadaL+QwcamadaL)/(2.*M_PI));
   double porod=poro*(1-compresPoro*(Pcamada-presRes2));
   double massCel=porod*(rQcamadaR*rQcamadaR-rQcamadaL*rQcamadaL)/2.;
   return massCel/vazTot;
}

double celradSimp::cflA(){
   double vazTot=0.;
   if(QwcamadaR<0.)vazTot+=fabs(QwcamadaR/(2.*M_PI));
   if(QwcamadaL>0.)vazTot+=fabs(QwcamadaL/(2.*M_PI));
   double porod=poro*(1-compresPoro*(Pcamada-presRes2));
   double massCel=(sW)*porod*(rQcamadaR*rQcamadaR-rQcamadaL*rQcamadaL)/2.;
   if(vazTot>1e-15)return massCel/vazTot;
   else return 10000000;
}

void celradSimp::evoluiSF(int& reinicia,int ciclo,double dpdt){

	double poro0=poro*(1-compresPoro*(Pini-presRes2));
	double area=(rQcamadaR*rQcamadaR-rQcamadaL*rQcamadaL)/2.;
	double multTO=poro0*rhostd*area/vbo;
	double multTA=poro0*area*rhoa;

	double rs1=flup.RS(pmed1, tRes)* 6.29 / 35.31467;
	double rs0=flup.RS(pmed0, tRes)* 6.29 / 35.31467;

	double dPoroRhosBO=0;
	double dPoroRhow=0;
	if(ciclo>0){
		double vbod=flup.BOFunc(Pini*1.0001, tRes);
		double porod=poro*(1-compresPoro*(Pini*1.0001-presRes2));
		dPoroRhosBO=rhostd*(porod/vbod-poro0/vbo)/(Pini*0.0001);
		double rhowd=flup.MasEspAgua(Pini*1.0001, tRes);
		dPoroRhow=(porod*rhowd-poro0*rhoa)/(Pini*0.0001);
	}


	double bo1=flup.BOFunc(pmed1, tRes);
	double bo0=flup.BOFunc(pmed0, tRes);

	double multR1;

	multR1=(1.-rhogstd*rs1/(bo1*rho1))*rho1;

	double multR0;
	multR0=(1.-rhogstd*rs0/(bo0*rho0))*rho0;


	double mo1=QfcamadaR/(2.*M_PI);
	double mo0=QfcamadaL/(2.*M_PI);
	double ma1=QwcamadaR/(2.*M_PI);
	double ma0=QwcamadaL/(2.*M_PI);

	double balanco=(1./multTO)*(multR1*mo1-multR0*mo0)+(1./multTA)*(rhoa1*ma1-rhoa0*ma0)-
			vbo*(sFini-sWini)*dPoroRhosBO*dpdt/(poro0*rhostd)-sWini*dPoroRhow*dpdt/(poro0*rhoa);

	double val=sFini+balanco*dt;
	if(val<satConata && sFini==satConata)val=satConata;
	else if(val>1. && sFini==1.)val=1.;
    double alfx=1.-val;
    double localtiny=1e-5;

	if(((alfx<=localtiny)&&(alfx>=-localtiny))){
		   sF=1.;
	}
	else if(alfx<-localtiny){
	      double dtaux;
	      dtaux=(1.-sFini)/(balanco);
	      if(reinicia==0){
	        dtSF=dtaux;
	        reiniciaSL=-1;
	        sF=1.;
	      }
	      else sF=1.;
	}
	else if((val<=(satConata+localtiny)&&val>=(satConata-localtiny))){
		   sF=fabs(satConata);
	}
	else if(val<(satConata-localtiny)){
	      double dtaux;
	      dtaux=(satConata-sFini)/(balanco);
	      if(reinicia==0){
	        dtSF=dtaux;
	        reiniciaSL=-1;
	        sF=fabs(satConata);
	      }
	      else sF=fabs(satConata);
	}
	else sF=val;


}

void celradSimp::evoluiSW(int& reinicia,int ciclo,double dpdt){

	dtSW=dt;
	double poro0=poro*(1-compresPoro*(Pini-presRes2));
	double area=(rQcamadaR*rQcamadaR-rQcamadaL*rQcamadaL)/2.;
	double multTA=poro0*area*rhoPaIni;

	double dPoroRhow=0;
	if(ciclo>0){
		double porod=poro*(1-compresPoro*(Pini*1.0001-presRes2));
		double rhowd=flup.MasEspAgua(Pini*1.0001, tRes);
		dPoroRhow=(porod*rhowd-poro0*rhoPaIni)/(Pini*0.0001);
	}

	double ma1;
	double ma0;

	ma1=QwcamadaR/(2.*M_PI);
	ma0=QwcamadaL/(2.*M_PI);

	double balanco=(1./multTA)*(rhoa1*ma1-rhoa0*ma0)-1*(sWini-1.*satConata)*dPoroRhow*dpdt/(poro0*rhoPaIni);

	double val=sWini+balanco*dt;
	if(val<satConata && sWini==satConata)val=satConata;
	else if(val>1. && sWini==1.)val=1.;
    double localtiny=1e-5;

	if(((val<=sF+localtiny)&&(val>=sF-localtiny))){
		   sW=sF;
	}
	else if(val>sF+localtiny){
	      double dtaux;
	      if(fabs(balanco)>1e-15)
	      dtaux=(sF-sWini)/(balanco);
	      else{
	    	  dtaux=0.;
	      }
	      if(reinicia==0 && dtaux>1e-5){
	        dtSW=dtaux;
	        reiniciaSW=-1;
	        sW=sF;
	      }
	      else sW=1.;
	}
	else if((val<=(satConata+localtiny)&&val>=(satConata-localtiny))){
		   sW=fabs(satConata);
	}
	else if(val<(satConata-localtiny)){
	      double dtaux;
	      if(fabs(balanco)>1e-15)
	      dtaux=(satConata-sWini)/(balanco);
	      else dtaux=0.;
	      if(reinicia==0 && dtaux>1e-5){
	        dtSW=dtaux;
	        reiniciaSW=-1;
	        sW=fabs(satConata);
	      }
	      else sW=fabs(satConata);
	}
	else sW=val;
}

void celradSimp::transcel(int idisc){

  double cond;
  double h1;
  double vr1;
  double vr2;
  double grav=9.82/98066.22;

  calcVazFWG();

  double area=(rQcamadaR*rQcamadaR-rQcamadaL*rQcamadaL)/2.;
  double poro0=poro*(1-compresPoro*(Pcamada-presRes2));
  double multTot;
  if(fabs((Pcamada-Pini)/Pini)<1e-3){
	  double dporo=-poro*compresPoro;
	  double porod=poro*(1-compresPoro*(Pcamada*1.0001-presRes2));
	  double dPoroRhoo=0;
	  double dPoroRhow=0;
	  double dPoroRhog=0;
	  double pmedT=0.5*(Pcamada+Pini);
	  double rhood;
	  double rhogd;
	  double titd;
	  double alfd;
	  double rhooe;
	  double rhoge;
	  double tite;
	  double alfe;
	  if(tipoModelOleo==1){
		  rhood=flup.MasEspLiq(pmedT*1.00001, tRes);
		  rhogd=flup.MasEspGas(pmedT*1.00001, tRes);
		  titd=flup.FracMassHidra(pmedT*1.00001, tRes);
		  alfd=0*titd+1*(titd/rhogd)/((titd/rhogd)+((1.-titd)/rhood));
		  rhooe=flup.MasEspLiq(pmedT*(1-0.00001), tRes);
		  rhoge=flup.MasEspGas(pmedT*(1-0.00001), tRes);
		  tite=flup.FracMassHidra(pmedT*(1-0.00001), tRes);
		  alfe=0*titd+1*(tite/rhoge)/((tite/rhoge)+((1.-tite)/rhooe));
	  }
	  else if(tipoModelOleo==0){
		  rhood=rhoRef*(1-compOleo*(presRes2-pmedT*1.00001));
		  rhogd=flup.MasEspGas(pmedT*1.00001, tRes);
		  alfd=0;
		  rhooe=rhoRef*(1-compOleo*(presRes2-pmedT*(1-0.00001)));
		  rhoge=flup.MasEspGas(pmedT*(1-0.00001), tRes);
		  alfe=0;
	  }
	  else {
		  rhood=0.;
		  rhogd=flup.MasEspGas(pmedT*1.00001, tRes);
		  titd=1.;
		  alfd=1.;
		  rhooe=0.;
		  rhoge=flup.MasEspGas(pmedT*(1-0.00001), tRes);
		  tite=1.;
		  alfe=1.;
	  }
	  dPoroRhoo=dporo*((1.-alf)*rhoP+alf*rhogP)+
		    poro0*(((1-alfd)*rhood+alfd*rhogd)-((1.-alfe)*rhooe+alfe*rhoge))/(pmedT*0.00002);

		  dPoroRhog=(porod*rhogd-poro0*rhogP)/(Pcamada*0.0001);
		  dPoroRhog=dporo*(rhogP)+
			    poro0*((rhogd)-(rhogP))/(Pcamada*0.0001);

	  dPoroRhow=dporo*(rhoa)+
		    poro0*flup.DMasEspAgua(pmedT, tRes);
	  multTot=((sF-sW-0*satConata)*dPoroRhoo+0.*(1.-sF)*dPoroRhog+(sW-1.*satConata)*dPoroRhow)*area;
  }
  else{
	  double poro0B=poro*(1-compresPoro*(Pini-presRes2));
	  double poro1B=poro*(1-compresPoro*(Pcamada-presRes2));
	  double tit0B;
	  double rho0B;
	  double rhog0B;
	  double rhoa0B;
	  double alf0B;
	  if(tipoModelOleo==1){
		  tit0B=flup.FracMassHidra(Pini, tRes);
		  rho0B=flup.MasEspLiq(Pini, tRes);
		  rhog0B=flup.MasEspGas(Pini, tRes);
		  rhoa0B=flup.MasEspAgua(Pini, tRes);
		  alf0B=(tit0B/rhog0B)/((tit0B/rhog0B)+((1.-tit0B)/rho0B));
	  }
	  else  if(tipoModelOleo==0){
		  rho0B=rhoRef*(1-compOleo*(presRes2-Pini));
		  rhog0B=flup.MasEspGas(Pini, tRes);
		  rhoa0B=flup.MasEspAgua(Pini, tRes);
		  alf0B=0;
	  }
	  else{
		  tit0B=1.;
		  rho0B=0.;
		  rhog0B=flup.MasEspGas(Pini, tRes);
		  rhoa0B=flup.MasEspAgua(Pini, tRes);
		  alf0B=1.;
	  }
	  multTot=((sF-sW-0*satConata)*(poro1B*((1.-alf)*rhoP+alf*rhogP)-poro0B*((1.-alf0B)*rho0B+alf0B*rhog0B))/(Pcamada-Pini)+
			  (sW-1.*satConata)*(poro1B*rhoa-poro0B*rhoa0B)/(Pcamada-Pini))*area;
  }

  double multTO=((1.-alf)*rhoP+alf*rhogP)*(sF-sW-sFini+sWini);
  double multTG=rhogP*(-sF+sFini);
  double multTA=rhoa*(sW-sWini);
  double termoSat=1*poro0*(multTO+multTG+multTA)*area/dt;

  for(int i=0;i<4;i++){
	  localvet[i]=0.;
	  for(int j=0;j<11;j++)localmat[i][j]=0.;
  }

  vr1=rm;
  vr2=r1;

  //if(idisc==0 || idisc==ncel-1){
	  //cond=kabsol1*fluc.rholStd*98066.22/fluc.VisFlu(1., tRes);
  //}

  if(idisc>0){
	  if(idisc<ncel-1){
  	  localmat[0][0]=((1.-alfmed0)*rho0+alfmed0*rhog0);
  	  localmat[0][1]=rhog0;
  	  localmat[0][2]=rhoa0;
  	  localmat[0][3]=multTot/dt;
  	  localmat[0][4]=-((1.-alfmed1)*rho1+alfmed1*rhog1);
  	  localmat[0][5]=-rhog1;
  	  localmat[0][6]=-rhoa1;
  	  localvet[0]=Pini*multTot/dt-termoSat;
	  }
	  else{
	  	  /*localmat[0][0]=0;
	  	  localmat[0][1]=0;
	  	  localmat[0][2]=0;
	  	  localmat[0][3]=1;
	  	  localmat[0][4]=0;
	  	  localmat[0][5]=0;
	  	  localmat[0][6]=0;
	  	  localvet[0]=presRes;*/

	  	  localmat[0][0]=((1.-alfmed0)*rho0+alfmed0*rhog0);
	  	  localmat[0][1]=rhog0;
	  	  localmat[0][2]=rhoa0;
	  	  localmat[0][3]=multTot/dt;
	  	  localmat[0][4]=-((1.-alfmed1)*rho1+alfmed1*rhog1);
	  	  localmat[0][5]=-rhog1;
	  	  localmat[0][6]=-rhoa1;
	  	  localvet[0]=Pini*multTot/dt-termoSat;


	  }
	  if(idisc<ncel-1){
		  double grav=9.82/98066.22;
		  double ciL;
		  ciL=darcyF1*rQcamadaR/drP1;
		  localmat[1][3]=ciL;
		  localmat[1][4]=1.;
		  localmat[1][7]=-ciL;
		  localvet[1]=-ciL*(zD1*((1.-alf1)*rhoP1+alf1*rhogP1)*grav-zD*((1.-alf)*rhoP+rhogP*alf)*grav);

		  ciL=0*darcyG1*rQcamadaR/drP1;
		  localmat[2][3]=ciL;
		  localmat[2][5]=1.;
		  localmat[2][7]=-ciL;
		  localvet[2]=-ciL*(-pcFG1+pcFGm+zD1*rhogP1*grav-zD*rhogP*grav);


		  ciL=darcyA1*rQcamadaR/drP1;
		  localmat[3][3]=ciL;
		  localmat[3][6]=1.;
		  localmat[3][7]=-ciL;
		  localvet[3]=-ciL*(pcAF1-pcAFm+zD1*rhoPa1*grav-zD*rhoPa*grav);
	  }
	  else{
		  /*double fracO;
		  double fracA;
		  double fracG;
		  fracO=darcyF1/(darcyF1+darcyA1+0*darcyG1);
		  fracA=darcyA1/(darcyF1+darcyA1+0*darcyG1);
		  fracG=0*darcyG1/(darcyF1+darcyA1+0*darcyG1);
		  h1=(darcyF0+0*darcyG0+darcyA0)/drcamada;
		  localmat[1][3]=fracO*h1*vr2;
		  localmat[1][4]=1.;
		  localvet[1]=fracO*h1*vr2*presRes;

		  localmat[2][3]=0*fracG*h1*vr2;
		  localmat[2][5]=1.;
		  localvet[2]=0*fracG*h1*vr2*presRes;

		  localmat[3][3]=fracA*h1*vr2;
		  localmat[3][6]=1.;
		  localvet[3]=fracA*h1*vr2*presRes;*/

		  double grav=9.82/98066.22;
		  double ciL;
		  ciL=darcyF1*rQcamadaR/drP0;
		  localmat[1][3]=ciL;
		  localmat[1][4]=1.;
		  localmat[1][7]=0;
		  localvet[1]=-ciL*(zD1*((1.-alf1)*rhoP1+alf1*rhogP1)*grav-zD*((1.-alf)*rhoP+rhogP*alf)*grav)+ciL*presRes;

		  ciL=0*darcyG1*rQcamadaR/drP0;
		  localmat[2][3]=ciL;
		  localmat[2][5]=1.;
		  localmat[2][7]=0;
		  localvet[2]=-ciL*(-pcFG1+pcFGm+zD1*rhogP1*grav-zD*rhogP*grav)+ciL*presRes;


		  ciL=darcyA1*rQcamadaR/drP0;
		  localmat[3][3]=ciL;
		  localmat[3][6]=1.;
		  localmat[3][7]=0;
		  localvet[3]=-ciL*(pcAF1-pcAFm+zD1*rhoPa1*grav-zD*rhoPa*grav)+ciL*presRes;


	  }
  }
  else{
	  double fracO;
	  double fracA;
	  double fracG;

		double ko;
		double ka;
		double dO;
		double dG;
		double dA;

		if((QwcamadaR+QfcamadaR+QgcamadaR)>=0.){
			if(tipoModelOleo==0)ko=fkF(sWR,alf);
			else ko=interpolaTabela(kRelFGCel.npont, 1.-sWR, kRelFGCel.satG, kRelFGCel.permRelG);
			ka=interpolaTabela(kRelFACel.npont, sWR, kRelFACel.satW, kRelFACel.permRelW);

			double mif;
			double mia;
			double mig;
			if(tipoModelOleo!=2)
			mif=flup.ViscOleo( PcamadaR, tRes)/1000.;
			else mif=0.;
			mig=flup.ViscGas( PcamadaR, tRes)/1000.;
			mia=flup.VisAgua(tRes)/1000.;
			double alfC;
			if(tipoModelOleo==1){
				double tit=flup.FracMassHidra(PcamadaR, tRes);
				alfC=(tit/rhogP1)/((tit/rhogP1)+((1.-tit)/rhoP1));
			}
			else if(tipoModelOleo==0){
				alfC=0.;
			}
			else{
				alfC=1.;
			}

			dO=ko/((1.-alfC)*mif+alfC*mig);
			dG=0.;
			dA=ka/mia;
		}
		else{
			if(tipoModelOleo==0)ko=fkF(sW,alf);
			else ko=interpolaTabela(kRelFGCel.npont, 1.-sW, kRelFGCel.satG, kRelFGCel.permRelG);
			ka=interpolaTabela(kRelFACel.npont, sW, kRelFACel.satW, kRelFACel.permRelW);

			double mif;
			double mia;
			double mig;
			if(tipoModelOleo!=2)
			mif=flup.ViscOleo( Pcamada, tRes)/1000.;
			else mif=0.;
			mig=flup.ViscGas( Pcamada, tRes)/1000.;
			mia=flup.VisAgua(tRes)/1000.;
			double alfC;
			if(tipoModelOleo==1){
				double tit=flup.FracMassHidra(Pcamada, tRes);
				alfC=(tit/rhogP)/((tit/rhogP)+((1.-tit)/rhoP));
			}
			else  if(tipoModelOleo==0){
				alfC=0;
			}
			else{
				alfC=1.;
			}

			dO=ko/((1.-alfC)*mif+alfC*mig);
			dG=0.;
			dA=ka/mia;
		}

	  fracO=dO/(dO+dA);
	  fracA=dA/(dO+dA);
	  fracG=0.;
	  h1=ip/(2*M_PI*rm*86400);


	  localmat[0][3]=-((1.+0*fracO+0*fracA+0*fracG)*h1*rm+1.*(dO+0*dG+dA)*(rQcamadaR)/drcamada);
	  localmat[0][7]=1.*(dO+0*dG+dA)*(rQcamadaR)/drcamada;
	  localvet[0]=-(1+0*fracO+0*fracA+0*fracG)*h1*rm*Pint+0.*(dO*rm/drcamada)*(zD1*rhoP1*grav-zD*rhoP*grav)+
			  0*(dG*rm/drcamada)*(-pcFG1+pcFGm+zD1*rhogP1*grav-zD*rhogP*grav)+
			  0*(dA*rm/drcamada)*(pcAF1-pcAFm+zD1*rhoPa1*grav-zD*rhoPa*grav);
	  localmat[1][3]=-fracO*h1*rm;
	  localmat[1][4]=1.;
	  localvet[1]=-fracO*h1*rm*Pint;
	  localmat[2][3]=-fracG*h1*rm;
	  localmat[2][5]=1.;
	  localvet[2]=-fracG*h1*rm*Pint;
	  localmat[3][3]=-fracA*h1*rm;
	  localmat[3][6]=1.;
	  localvet[3]=-fracA*h1*rm*Pint;
  }


}

void celradSimp::FeiticoDoTempo(){
	 Pcamada=Pini;
	 QcamadaR=QiniR;
	 QcamadaL=QiniL;
	 QwcamadaR=Qwini;
	 QfcamadaR=Qfini;
	 QgcamadaR=Qgini;
	 sF=sFini;
	 sW=sWini;
}

void celradSimp::FeiticoDoTempoPQ(){
	 Pcamada=Pini;
	 QcamadaR=QiniR;
	 QcamadaL=QiniL;
	 QwcamadaR=Qwini;
	 QfcamadaR=Qfini;
	 QgcamadaR=Qgini;
}
