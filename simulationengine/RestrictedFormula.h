#pragma once
#include <boost/json.hpp>
#include <cmath>
#include <initializer_list>
#include <stdexcept>
#include <vector>

// Validated once per upload. No Python runtime or allocation in the vehicle loop.
class RestrictedFormula {
    enum Op { Number, Variable, Add, Sub, Mul, Div, Less, Le, Greater, Ge, Eq, Ne, Min, Max, Abs, If };
    struct Node {
        Op op;
        double value = 0;
        int args[3]{};
    };
    std::vector<Node> nodes;

    int parse(const boost::json::value& expr, int inputs, int depth) {
        if (depth > 12 || nodes.size() >= 128) throw std::invalid_argument("Formula too complex");
        const int index = static_cast<int>(nodes.size());
        nodes.push_back({Number});
        if (expr.is_number()) {
            const double value = expr.to_number<double>();
            if (!std::isfinite(value) || std::abs(value) > 1e8) throw std::invalid_argument("Invalid constant");
            nodes[index].value = value;
            return index;
        }
        const auto& row = expr.as_array();
        const auto& name = row.at(0).as_string();
        if (name == "v" && row.size() == 2) {
            auto input = row[1].as_int64();
            if (input < 0 || input >= inputs) throw std::invalid_argument("Invalid input");
            nodes[index] = {Variable, double(input)};
            return index;
        }
        static const char* names[] = {"+","-","*","/","<","<=",">",">=","==","!=","min","max","abs","if"};
        for (int code = Add; code <= If; ++code) {
            if (name != names[code - Add]) continue;
            int argc = code == If ? 3 : code == Abs ? 1 : 2;
            if (row.size() != argc + 1u) throw std::invalid_argument("Invalid argument count");
            nodes[index].op = static_cast<Op>(code);
            for (int i = 0; i < argc; ++i) {
                const int child = parse(row[i+1], inputs, depth+1);
                nodes[index].args[i] = child;
            }
            return index;
        }
        throw std::invalid_argument("Unknown formula instruction");
    }

    double evaluate(int index, const double* inputs) const {
        const auto& node = nodes[index];
        if (node.op == Number) return node.value;
        if (node.op == Variable) return inputs[int(node.value)];
        double a = evaluate(node.args[0], inputs);
        if (!std::isfinite(a)) return NAN;
        if (node.op == Abs) return std::abs(a);
        if (node.op == If) return evaluate(node.args[a != 0 ? 1 : 2], inputs);
        double b = evaluate(node.args[1], inputs);
        if (!std::isfinite(b)) return NAN;
        switch (node.op) {
        case Add: return a+b;
        case Sub: return a-b;
        case Mul: return a*b;
        case Div: return b == 0 ? NAN : a/b;
        case Less: return a<b;
        case Le: return a<=b;
        case Greater: return a>b;
        case Ge: return a>=b;
        case Eq: return a==b;
        case Ne: return a!=b;
        case Min: return (std::min)(a,b);
        case Max: return (std::max)(a,b);
        default: return NAN;
        }
    }
public:
    RestrictedFormula() = default;
    RestrictedFormula(const boost::json::value& expr, int inputs) { parse(expr, inputs, 0); }
    double operator()(std::initializer_list<double> inputs, double fallback) const {
        const double value = nodes.empty() ? fallback : evaluate(0, inputs.begin());
        return std::isfinite(value) ? value : fallback;
    }
};

inline RestrictedFormula custom_following, custom_lane_change;
