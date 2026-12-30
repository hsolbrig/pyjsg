# JSON Schema Grammar
## A JSG definition consists of three sections:
1) Directives -- `.TYPE`, `.IGNORE` and `.IMPORT` directives
2) Definitions -- JSON Object and Arrary definitions
3) Lexical Rules -- string and number matching rules


## Directives
### .TYPE directive
The `.TYPE` directive:
1) Identifies a single property that names the JSG production type of a JSON object
2) (Optionally) lists one or more production types that do not use the `.TYPE` discriminator

#### Syntax
  `.TYPE` \<type\> [`-` \<type\> [\<type\> ...]] `;`

| JSG | JSON | result |
| --- | ---- | ------ |
| doc { a:. } | {"a":"hello"} | pass |
| | {"type": "doc", "a":"hello"} | fail |
| .TYPE type; doc {a:.} | {"type": "doc", "a":"hello"} | pass |
| | {"type": "doc", "a":{"a":0}} | fail |
| | {"a":"hello"} | (depends on context) |

### .IGNORE directive
The `.IGNORE` directive identifies a list of properties to globally ignore.

#### Syntax
  `.IGNORE` \<type\> \[\<type\> ...] `;`
  
#### Examples

| JSG | JSON | result |
| --- | ---- | ------ |
| doc {a:@string} | {"a":"hello"} | pass |
| | {"id": "doc", "a":"hello"} | fail |
| .IGNORE id, idx; doc {a:@string} | {"id": "doc", "a":"hello", "idx":243} | pass |
| | {"id": "doc", "a":"hello", "foo":243} | fail |

### .IMPORT directive
`.IMPORT "lib/common.jsg";` adds the definitions in another schema. The reference is a URL, relative to the schema that it is in, so it works the same way whether that was loaded from a path, a `file:` URL or the web. Write a space in a file name as `%20`. A schema from the web can't import a `file:` URL.

Each schema is parsed by itself, and has to define the terminals that its own terminals use. Then the definitions are merged:

| Situation | Result | Lint |
| --------- | ------ | ---- |
| The importing schema and an import define the same name | The importing schema's definition is used, by the import's definitions too | |
| Two imports define the same name differently | The first one is used | warning |
| Two imports define the same name the same way, or both import the same schema | | |
| A schema defines a name twice, with or without imports | The last one is used | warning |
| An import has a `.TYPE` or `.IGNORE` that the main schema doesn't | It has no effect | warning |
| Schemas import each other | | error |

For a schema that isn't in a file, pass the URL or path that its imports are relative to: `JSGValidator(text, url)`. The default is the current directory.

## Definitions
A JSG definition consists of the definition name followed by the definition enclosed in curly braces (`{` ... `}`) 

| JSG | Description |
| --- | ----------- |
| \<identifier\> `:` \<valueType\> [\<cardinality\>] | \<identifier\> is any valid JSON string, with the exception that the enclosing quotes can be double (`"`), single (`'`) or omitted completely if the string consists solely of a-z, A-Z, 0-9 and @ characters. |


### Value Type
| Type | Description | Example |
| ---- | ----------- | ------- |
| \<quoted string\> | Fixed value | doc {a:"hello"} |
| \<builtin type\> | Builtin JSON type (w/ extensions). Possible values are:<br/><br/>@string   : JSON `string` <br/>@number : JSON `number`<br/>@int : JSON `number` without a fractional part, however it's written: `17.0` is one<br/>@bool: `true` or `false`<br/>@null : `null`<br/>@array : a JSON `array` (`[` ... `]`)<br/>@object : a JSON `object` ( `{` ... `}`) | doc {a:@number}
| \<any\> | Any JSON type.  Represented by a single dot (`.`) | doc {a: .} |
| \<pattern reference\> | The name of a lexical pattern defined in the Lexical Rules | doc {a: HEX4 }<br/><br/>@terminals<br/>HEX4: HEX HEX HEX HEX<br/>HEX : [0-9] | [A-F] | [a-f] ; |
| \<identifier reference\>| A reference to a JSG definition.  | person {legal: name, alt: alias }<br/>name {first: @string, last: @string}<br/>alias [name] |
| (empty) | An empty object. | doc {} |
| \<sequence\> |

## Syntax shared with JavaScript
[ericprud/jsg](https://github.com/ericprud/jsg) is an implementation of JSG in JavaScript, and its README describes the language in more detail. Both run the grammars and data in [conformance.json](tests/test_validator/conformance.json). They agree that:

* `@terminals` is optional and has no effect. Terminals and rules can be in any order.
* Commas between properties are optional. A comma after the last one allows any other properties, as does `...`.
* A cardinality says how many properties there are, and they all have different names. `name:TYPE*` used to be an array, but it is now the same as `name:TYPE?`, with a warning. For an array, use `name:[TYPE*]`. Choices of names, rules and name patterns stand for several properties: `{ (home|work):TEL{2} }` needs both, and `{ facet* }` allows any number of the alternatives of `facet`.
* An object matches if there is any way to assign its properties to the parts of its definition. The generated Python classes are more lenient about how many properties there are.
* A definition that nothing can satisfy, such as `{ a:B{2} }`, gets a `JSGWarning`. `JSGValidator(schema, lint='error')` raises an error instead, as does `python -m pyjsg.validator -e`.
* `(a|b):TYPE` and `(a b):TYPE` are one of `a` and `b`.
* `x = A | B;` is a choice of types or of properties, depending on what `A` and `B` are. Parentheses around it are optional.
* Terminals match the text of strings, numbers and booleans, but never `null`. `[0-9]+` matches `1` and `"1"`. End a terminal with a type, `N : [0-9]+ @int ;`, to restrict it.
* `@string`, `@number`, `@object` and `@array` are the types of [RFC 8259](https://www.rfc-editor.org/rfc/rfc8259), `@bool` is its `true` and `false`, and `@null` is its `null`. `@int` is a `@number` without a fractional part.
* Grammars describe values, not text. A number is an IEEE 754 double, so `17` and `17.0` are the same, integers beyond 2<sup>53</sup> may be rounded and `1e400` is not a `@number`. The text of a number is its canonical form in [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785#section-3.2.2.3), which is what JavaScript writes: `17`, `0.00001`, `1e-7`.
* If an object has two properties with the same name, only the one that the JSON parser returns counts, which in Python is the last.

Python modules that were generated by earlier versions of pyjsg keep their behavior: terminals only match strings, and `@int`, `@number` and `@bool` also accept strings such as `"17"`. Generate them again to get the rules above.
* Quoted strings end at the next quote of the same kind, so use `'"'` for a double quote.
* Comments start with `#` or `//`.
