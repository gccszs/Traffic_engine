#pragma once
#include <boost/graph/graph_traits.hpp>   
#include <boost/graph/adjacency_list.hpp>  

class RoadBase;
class Edge;
class RoadPath;
class PathRelation;
using namespace boost;

typedef boost::adjacency_list<listS, vecS, bidirectionalS, RoadBase*, Edge*> TransportNetworkGraphType;
typedef boost::adjacency_list<listS, vecS, undirectedS, RoadPath*, PathRelation*>PathNetworkType;
// 顶点描述符
typedef graph_traits<PathNetworkType>::vertex_descriptor PathVertex;
typedef graph_traits<TransportNetworkGraphType>::vertex_descriptor RoadVertex;
typedef graph_traits<TransportNetworkGraphType>::edge_descriptor RoadEdge;

typedef graph_traits<PathNetworkType>::edge_descriptor PathEdge;
// 顶点迭代器
typedef graph_traits<PathNetworkType>::vertex_iterator PathVertex_iter;
typedef graph_traits<PathNetworkType>::out_edge_iterator PathOutEdge_iter;
typedef graph_traits<PathNetworkType>::edge_iterator PathEdge_iter;

typedef graph_traits<TransportNetworkGraphType>::vertex_iterator RoadVertex_iter;
typedef graph_traits<TransportNetworkGraphType>::edge_iterator RoadEdge_iter;
typedef graph_traits<TransportNetworkGraphType>::out_edge_iterator RoadOutEdge_iter;
typedef graph_traits<TransportNetworkGraphType>::in_edge_iterator RoadInEdge_iter;
// 遍历图中所有顶点
typedef std::pair<PathVertex_iter, PathVertex_iter> PathVertexIterPair;
typedef std::pair<RoadVertex_iter, RoadVertex_iter> RoadVertexIterPair;
typedef std::pair<RoadEdge_iter, RoadEdge_iter> RoadEdgeIterPair;

typedef std::pair<PathEdge_iter, PathEdge_iter> PathEdgeIterPair;
