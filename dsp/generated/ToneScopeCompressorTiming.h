/* ------------------------------------------------------------
name: "ToneScopeCompressorTiming"
version: "1.0.0"
Code generated with Faust 2.88.0 (https://faust.grame.fr)
Compilation options: -lang cpp -fpga-mem-th 4 -light -ct 1 -cn ToneScopeCompressorTiming -es 1 -mcd 16 -mdd 1024 -mdy 33 -double -ftz 0
------------------------------------------------------------ */

#ifndef  __ToneScopeCompressorTiming_H__
#define  __ToneScopeCompressorTiming_H__

#ifndef FAUSTFLOAT
#define FAUSTFLOAT float
#endif 

#include <algorithm>
#include <cmath>
#include <cstdint>
#ifndef FAUST_INT_WRAP
#define FAUST_INT_WRAP
inline int faust_wrap_add(int a, int b) { return int((unsigned int)a + (unsigned int)b); }
inline int faust_wrap_sub(int a, int b) { return int((unsigned int)a - (unsigned int)b); }
inline int faust_wrap_mul(int a, int b) { return int((unsigned int)a * (unsigned int)b); }
#endif


#ifndef FAUSTCLASS 
#define FAUSTCLASS ToneScopeCompressorTiming
#endif

#ifdef __APPLE__ 
#define exp10f __exp10f
#define exp10 __exp10
#endif

#if defined(_WIN32)
#define RESTRICT __restrict
#else
#define RESTRICT __restrict__
#endif


class ToneScopeCompressorTiming : public dsp {
	
 private:
	
	int fSampleRate;
	
 public:
	ToneScopeCompressorTiming() {
	}
	
	ToneScopeCompressorTiming(const ToneScopeCompressorTiming&) = default;
	
	virtual ~ToneScopeCompressorTiming() = default;
	
	ToneScopeCompressorTiming& operator=(const ToneScopeCompressorTiming&) = default;
	
	void metadata(Meta* m) { 
		m->declare("compile_options", "-lang cpp -fpga-mem-th 4 -light -ct 1 -cn ToneScopeCompressorTiming -es 1 -mcd 16 -mdd 1024 -mdy 33 -double -ftz 0");
		m->declare("filename", "compressor-timing.dsp");
		m->declare("name", "ToneScopeCompressorTiming");
		m->declare("version", "1.0.0");
	}

	virtual int getNumInputs() {
		return 2;
	}
	virtual int getNumOutputs() {
		return 2;
	}
	
	static void classInit(int sample_rate) {
	}
	
	virtual void instanceConstants(int sample_rate) {
		fSampleRate = sample_rate;
	}
	
	virtual void instanceResetUserInterface() {
	}
	
	virtual void instanceClear() {
	}
	
	virtual void init(int sample_rate) {
		classInit(sample_rate);
		instanceInit(sample_rate);
	}
	
	virtual void instanceInit(int sample_rate) {
		instanceConstants(sample_rate);
		instanceResetUserInterface();
		instanceClear();
	}
	
	virtual ToneScopeCompressorTiming* clone() {
		return new ToneScopeCompressorTiming(*this);
	}
	
	virtual int getSampleRate() {
		return fSampleRate;
	}
	
	virtual void buildUserInterface(UI* ui_interface) {
		ui_interface->openVerticalBox("ToneScopeCompressorTiming");
		ui_interface->closeBox();
	}
	
	virtual void compute(int count, FAUSTFLOAT** RESTRICT inputs, FAUSTFLOAT** RESTRICT outputs) {
		FAUSTFLOAT* input0 = inputs[0];
		FAUSTFLOAT* input1 = inputs[1];
		FAUSTFLOAT* output0 = outputs[0];
		FAUSTFLOAT* output1 = outputs[1];
		for (int i0 = 0; i0 < count; i0 = faust_wrap_add(i0, 1)) {
			double fTemp0 = static_cast<double>(input0[i0]);
			output0[i0] = static_cast<FAUSTFLOAT>(((fTemp0 < 7.39583333) ? 1.0 : ((fTemp0 < 7.72916667) ? 0.75 * (fTemp0 + -7.39583333) + 1.0 : ((fTemp0 < 8.0625) ? 0.75 * (fTemp0 + -7.72916667) + 1.25 : ((fTemp0 < 8.72916667) ? 0.75 * (fTemp0 + -8.0625) + 1.5 : ((fTemp0 < 9.375) ? 0.774193548 * (fTemp0 + -8.72916667) + 2.0 : ((fTemp0 < 10.0208333) ? 0.774193548 * (fTemp0 + -9.375) + 2.5 : ((fTemp0 < 10.6458333) ? 0.8 * (fTemp0 + -10.0208333) + 3.0 : ((fTemp0 < 11.2708333) ? 0.8 * (fTemp0 + -10.6458333) + 3.5 : ((fTemp0 < 12.4791667) ? 0.827586207 * (fTemp0 + -11.2708333) + 4.0 : ((fTemp0 < 13.6458333) ? 0.857142857 * (fTemp0 + -12.4791667) + 5.0 : ((fTemp0 < 14.7708333) ? 0.888888889 * (fTemp0 + -13.6458333) + 6.0 : ((fTemp0 < 15.8958333) ? 0.888888889 * (fTemp0 + -14.7708333) + 7.0 : ((fTemp0 < 18.0625) ? 0.923076923 * (fTemp0 + -15.8958333) + 8.0 : ((fTemp0 < 21.2083333) ? 0.953642384 * (fTemp0 + -18.0625) + 1e+01 : ((fTemp0 < 24.2708333) ? 0.979591837 * (fTemp0 + -21.2083333) + 13.0 : ((fTemp0 < 28.2916667) ? 0.994818653 * (fTemp0 + -24.2708333) + 16.0 : ((fTemp0 < 33.2708333) ? 1.0041841 * (fTemp0 + -28.2916667) + 2e+01 : ((fTemp0 < 38.2083333) ? 1.01265823 * (fTemp0 + -33.2708333) + 25.0 : ((fTemp0 < 48.0625) ? 1.01479915 * (fTemp0 + -38.2083333) + 3e+01 : ((fTemp0 < 57.9166667) ? 1.01479915 * (fTemp0 + -48.0625) + 4e+01 : ((fTemp0 < 77.7291667) ? 1.00946372 * (fTemp0 + -57.9166667) + 5e+01 : ((fTemp0 < 107.583333) ? 1.00488486 * (fTemp0 + -77.7291667) + 7e+01 : fTemp0 + -7.58333333)))))))))))))))))))))));
			double fTemp1 = static_cast<double>(input1[i0]);
			output1[i0] = static_cast<FAUSTFLOAT>(((fTemp1 < 22.7708333) ? 1e+01 : ((fTemp1 < 23.6666667) ? 1.11627907 * (fTemp1 + -22.7708333) + 1e+01 : ((fTemp1 < 24.5625) ? 1.11627907 * (fTemp1 + -23.6666667) + 11.0 : ((fTemp1 < 25.4375) ? 1.14285714 * (fTemp1 + -24.5625) + 12.0 : ((fTemp1 < 26.3333333) ? 1.11627907 * (fTemp1 + -25.4375) + 13.0 : ((fTemp1 < 27.2291667) ? 1.11627907 * (fTemp1 + -26.3333333) + 14.0 : ((fTemp1 < 29.0625) ? 1.09090909 * (fTemp1 + -27.2291667) + 15.0 : ((fTemp1 < 31.8541667) ? 1.07462687 * (fTemp1 + -29.0625) + 17.0 : ((fTemp1 < 36.625) ? 1.04803493 * (fTemp1 + -31.8541667) + 2e+01 : ((fTemp1 < 41.4791667) ? 1.03004292 * (fTemp1 + -36.625) + 25.0 : ((fTemp1 < 51.2916667) ? 1.01910828 * (fTemp1 + -41.4791667) + 3e+01 : ((fTemp1 < 61.1666667) ? 1.01265823 * (fTemp1 + -51.2916667) + 4e+01 : ((fTemp1 < 81.0416667) ? 1.00628931 * (fTemp1 + -61.1666667) + 5e+01 : ((fTemp1 < 110.958333) ? 1.00278552 * (fTemp1 + -81.0416667) + 7e+01 : ((fTemp1 < 160.875) ? 1.00166945 * (fTemp1 + -110.958333) + 1e+02 : ((fTemp1 < 210.833333) ? 1.00083403 * (fTemp1 + -160.875) + 1.5e+02 : ((fTemp1 < 310.8125) ? 1.00020838 * (fTemp1 + -210.833333) + 2e+02 : ((fTemp1 < 510.770833) ? 1.00020838 * (fTemp1 + -310.8125) + 3e+02 : ((fTemp1 < 1010.75) ? 1.00004167 * (fTemp1 + -510.770833) + 5e+02 : fTemp1 + -10.75))))))))))))))))))));
		}
	}

};

#endif
