// Grammar for jsg files
// Derived from https://github.com/ericprud/jsglib/blob/master/doc/jsglib.bnf

parser grammar jsgParser;

options {tokenVocab = jsgLexer; }

doc					: directive* grammarElt* EOF ;
directive           : typeDirective | ignoreDirective | importDirective ;
typeDirective       : TYPE name typeExceptions? SEMI ;
typeExceptions      : DASH idref+ ;
ignoreDirective	    : IGNORE name* SEMI ;                          // references to objects, arrays
importDirective     : IMPORT STRING SEMI ;

grammarElt			: objectDef
                    | arrayDef
                    | ruleDef
                    | lexerRuleSpec
                    ;

defName             : ID | LEXER_ID_REF ;

// JSON object definition
objectDef			: defName objectExpr ;
objectExpr			: OBRACE membersDef? CBRACE
					| OBRACE MAPSTO valueType ebnfSuffix? CBRACE        // the same as { . -> T }
					;

// JSON object members
membersDef          : COMMA
                    | member+ (BAR altMemberDef)* (BAR lastComma)? ;
altMemberDef        : member* ;
member              : pairDef COMMA? ;                                  // a comma after the last one is ...
lastComma           : COMMA ;


// JSON pair definition
pairDef     		: idref ebnfSuffix?                                 // Must reference a ruleDef with properties
                    | propertyDef
                    ;
propertyDef         : name COLON valueType ebnfSuffix?                  // name : value [cardinality]
					| OPREN name (BAR? name)+ CPREN COLON valueType ebnfSuffix?     // one of the names
					| (ID | LEXER_ID_REF | ANY) MAPSTO valueType ebnfSuffix?        // names that match a pattern
					| ELLIPSIS                                          // the same as . -> .*
					| OPREN propertyGroup (BAR propertyGroup)+ CPREN    // one of the groups
					;
propertyGroup       : propertyDef+ ;
name                : ID | LEXER_ID_REF | STRING ;


// JSON array definition: a sequence of members, followed by members that it has to include
arrayDef			: defName arrayExpr ;
arrayExpr			: OBRACKET arrayMembers (COMMA arrayMembers)* arrayIncludes* CBRACKET;
arrayIncludes       : AMP arrayMembers ;
arrayMembers        : valueType (BAR valueType)* ebnfSuffix? ;

// Substitution parameters. A rule stands for a set of properties or for a type of value.  Alternatives that are just
// an idref can be either: it depends on what they refer to.
ruleDef             : defName EQUALS ruleAlt (BAR ruleAlt)* SEMI ;
ruleAlt             : COMMA
                    | member+
                    | ruleValue
                    |
                    ;
ruleValue           : nonRefValueType (DASH typeAtom)*
                    | idref (DASH typeAtom)+
                    ;

builtinValueType    : jsonType | ANY ;
jsonType            : JSON_STRING
                    | JSON_NUMBER
                    | JSON_INT
                    | JSON_BOOL
                    | JSON_NULL
                    | JSON_ARRAY
                    | JSON_OBJECT
                    ;
valueType  		    : (idref | nonRefValueType) (DASH typeAtom)* ;      // a type, except for others
typeAtom            : idref                             // reference to objectDef, arrayDef or ruleDef
                    | nonRefValueType
                    ;
nonRefValueType  	: LEXER_ID_REF                      // string / number / bool constraint
					| STRING                            // fixed value string
					| INT (RANGE INT?)?                 // fixed integer, or a range of them
					| DOLLAR name                       // the value of another property of the object
					| builtinValueType                  // builtin json type
					| objectExpr                        // unnamed objectDef
					| arrayExpr                         // unnamed arrayDef
					| OPREN typeAlternatives CPREN      // choice of any of the above
					;
typeAlternatives    : valueType (BAR valueType)+ ;

idref               : ID ;

// Cardinality -- {n} == {n,n}, {n,} == {n,*}
ebnfSuffix          : QMARK
					| STAR
					| PLUS
					| OBRACE INT (COMMA (INT|STAR)?)? CBRACE
					;


// JSON string / number / bool / null constraints
lexerRules          : lexerRuleSpec* ;
lexerRuleSpec		: TERMINAL_DEF lexerRuleBlock SEMI ;
lexerRuleBlock   	: lexerAltList jsonType? ;
lexerAltList     	: lexerAlt (BAR lexerAlt)* ;
lexerAlt         	: lexerElements | ;
lexerElements    	: lexerElement+ ;
lexerElement     	: lexerAtom ebnfSuffix?
					| lexerBlock ebnfSuffix?
					;
lexerBlock       	: OPREN lexerAltList CPREN ;
lexerAtom        	: lexerTerminal
					| LEXER_CHAR_SET
					| ANY
					;
lexerTerminal       : LEXER_ID
					| STRING
					;
