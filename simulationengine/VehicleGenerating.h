#pragma once
#include "Setting.h"
#include <random>
#include <memory>
#include <chrono>
#include <cmath>
#include <stdexcept>
#include <limits>

// 根据不同的分布获取车辆生成的随机间隔时间(seconds)。 所有实现的分布都与车流生成速度相关，
// 即实现的效果为在一段时间内的车流生成速度为定值rate。 使用时，首先使用vpm_to_interval将
// 生成速率rate转换成生成间隔average_interval，然后构建生成类对象。需要注意rate单位为辆/分钟，
// average_interval单位为秒。

class VehGeneratingInterval {
public:
	static void seed_random(unsigned int seed) { random_engine()->seed(seed); }
	virtual ~VehGeneratingInterval() = default;
	virtual double operator()() = 0;
protected:
	static double positive(double value) {
		if (!std::isfinite(value) || value <= 0) throw std::invalid_argument("Distribution parameter must be finite and positive");
		return value;
	}
	static int positive_shape(int value) {
		if (value <= 0) throw std::invalid_argument("Gamma shape must be positive");
		return value;
	}
	static std::shared_ptr<std::mt19937> random_engine() {
		static auto r = std::make_shared<std::mt19937>(
			static_cast<unsigned int>(std::chrono::system_clock::now().time_since_epoch().count()));
		return r;
	}
};
// 指数分布
// average_interval: 平均间隔时间(期望)
class ExponentialInterval : public VehGeneratingInterval {
public:
	explicit ExponentialInterval(double average_interval) : distribution(1.0 / positive(average_interval)) {
	}
	double operator()() override {
		return distribution(*VehGeneratingInterval::random_engine());
	}
private:
	std::exponential_distribution<double> distribution;
};

// 均匀分布
// average_interval: 平均间隔时间
class UniformInterval : public VehGeneratingInterval {
public:
	explicit UniformInterval(double average_interval) : distribution(0.0, positive(2.0 * positive(average_interval))) {
	}
	double operator()() override {
		return distribution(*VehGeneratingInterval::random_engine());
	}
private:
	std::uniform_real_distribution<double> distribution;
};

// 伽马分布（等价于n个参数为average_interval的指数分布）
// n: 指数分布个数
// average_interval: 指数分布参数
class GammaInterval : public VehGeneratingInterval {
public:
	explicit GammaInterval(int n, double average_interval) : distribution(positive_shape(n), positive(average_interval) / positive_shape(n)) {
	}
	double operator()() override {
		return distribution(*VehGeneratingInterval::random_engine());
	}
private:
	std::gamma_distribution<double> distribution;
};

// 正态分布
// average_interval: 均值
// stddev: 方差
class NormalInterval : public VehGeneratingInterval {
public:
	explicit NormalInterval(double average_interval, double stddev) : distribution(positive(average_interval), positive(stddev)) {
	}
	double operator()() override {
		double interval;
		do { interval = distribution(*VehGeneratingInterval::random_engine()); } while (interval <= 0.0 || !std::isfinite(interval));
		return interval;
	}
private:
	std::normal_distribution<double> distribution;
};

class VehicleGenModel {
public:
	static std::unique_ptr<VehGeneratingInterval> from(int i, double demand, double extraParams) {
		if (demand == 0) return nullptr; // Disabled demand, no distribution needed.
		if (!std::isfinite(demand) || demand < 0)
			throw std::invalid_argument("Vehicle generation demand must be finite and positive");
		if ((i == ModelType::Gamma && (!std::isfinite(extraParams) || extraParams < 1 || extraParams > (std::numeric_limits<int>::max)())) ||
			(i == ModelType::Normal && (!std::isfinite(extraParams) || extraParams <= 0)))
			throw std::invalid_argument("Invalid vehicle generation distribution parameter");
		double d = VehicleGenModel::vpm_to_interval(demand);
		switch (static_cast<ModelType>(i))
		{
		case ModelType::Uniform: {
			return std::make_unique<UniformInterval>(d);
		} break;
		case ModelType::Exponential: {
			return std::make_unique<ExponentialInterval>(d);
		} break;
		case ModelType::Gamma: {
			return std::make_unique<GammaInterval>(static_cast<int>(extraParams), d);
		} break;
		case ModelType::Normal: {
			return std::make_unique<NormalInterval>(d, extraParams);
		} break;
		default:
			throw std::invalid_argument("Unknown vehicle generation model");
		}
	}

private:
	enum ModelType {
		Uniform = 0,
		Exponential = 1,
		Gamma = 2,
		Normal = 3
	};
	// 车辆/分钟 -> 生成间隔
	static double vpm_to_interval(double vpm) {
		return 1.0 / (vpm / 60.0);
	}
};